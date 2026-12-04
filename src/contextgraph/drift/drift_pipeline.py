"""Canonical drift pipeline (§7.3 Steps 4–9, PART4 Task 4.9).

Wires diff → impact → severity → remediation → patches over fixture (or
real) version graphs and agent snapshots. Severity inputs split visibly:
DERIVED from the change (breakage shape, directness rule, assumption flag)
plus fixture-DECLARED labels (criticality per OPEN Q2, constraint,
conflicting) passed in as `labels`. The report records both per agent.
"""

from __future__ import annotations

import rdflib
from rdflib.namespace import RDF

from .patch import build_patch
from .remediation import remediate
from .severity import verdict
from .sparql_diff import diff_snapshot
from .traversal import traverse

CTX = "http://context.example.org/"
TYPE = str(RDF.type)


def _subjects(triples):
    return {t[0] for t in triples}


def derive_inputs(agent: str, snapshot: rdflib.Graph, version: rdflib.Graph, diff: dict) -> dict:
    """Derive breakage / directness / assumption from the change shape.

    - breakage "signature": a type triple was removed (subject deleted) or a
      removed edge now dangles (its object is gone from the version).
    - directness: 1-hop when a tracked subject vanished entirely; 2-hop when
      a tracked subject persists with changed own triples (modifications,
      additions, or removals whose object still exists); 3+ when the agent's
      own triples are intact but a referenced symbol vanished.
    - assumption invalidated: any removal or modification present.
    """
    removals = diff.get("removals", [])
    modifications = diff.get("modifications", [])
    additions = diff.get("additions", [])
    tracked = {str(s) for s in snapshot.subjects()}
    version_subjects = {str(s) for s in version.subjects()}
    version_triples = set(version)

    signature = any(p == TYPE for _, p, _ in removals)
    if not signature:
        mentioned = {str(t[0]) for t in version_triples} | {str(t[2]) for t in version_triples}
        for _, _, o in removals:
            if o not in mentioned:
                signature = True
                break
    if signature:
        breakage = "signature"
    elif additions and not removals and not modifications:
        breakage = "additive"
    else:
        breakage = "cosmetic"

    vanished_tracked = [s for s in _subjects(removals) | {m[0] for m in modifications}
                        if s in tracked and s not in version_subjects]
    if vanished_tracked:
        hops = 1
    else:
        mentioned = {str(t[0]) for t in version_triples} | {str(t[2]) for t in version_triples}
        own_change = (
            any(m[0] in tracked for m in modifications)
            or any(a[0] in tracked for a in additions)
            or any(s in tracked and o in mentioned for s, _, o in removals))
        hops = 2 if own_change else 3
    return {"breakage": breakage, "directness": hops,
            "assumption": bool(removals or modifications)}


def run(version: rdflib.Graph, version_id: str, snapshots: dict,
        labels: dict | None = None, snapshot_id_prefix: str = "urn:agent_snapshot") -> dict:
    """Run the canonical scenario. snapshots: {agent: Graph}. labels:
    {agent: {criticality, constraint, conflicting}}. Returns per-agent
    results plus the report sentence."""
    labels = labels or {}
    agents = {}
    for agent in sorted(snapshots):
        snapshot = snapshots[agent]
        diff = diff_snapshot(version, version_id, snapshot, "%s_%s" % (snapshot_id_prefix, agent))
        has_diff = any(diff.values())
        if not has_diff:
            agents[agent] = {"diff": diff, "impact": {}, "severity": verdict(False),
                             "remediation": remediate(0.0), "patch": None}
            continue
        derived = derive_inputs(agent, snapshot, version, diff)
        declared = labels.get(agent, {})
        scored = verdict(True,
                         criticality=declared.get("criticality", "normal"),
                         breakage=derived["breakage"],
                         directness=derived["directness"],
                         assumption=derived["assumption"],
                         constraint=declared.get("constraint", False),
                         conflicting=declared.get("conflicting", False))
        changed = _subjects(diff["removals"]) | {m[0] for m in diff["modifications"]}
        impact = traverse(version, sorted(changed))
        snapshot_now = sorted({(str(s), str(p), str(o)) for s in snapshot.subjects()
                               for p, o in version.predicate_objects(rdflib.URIRef(s))})
        agents[agent] = {
            "diff": diff, "impact": impact, "severity": scored,
            "severity_inputs": {"derived": derived, "declared": {
                "criticality": declared.get("criticality", "normal"),
                "constraint": declared.get("constraint", False),
                "conflicting": declared.get("conflicting", False)}},
            "remediation": remediate(scored["score"]),
            "patch": build_patch(agent, diff, scored, remediate(scored["score"]), snapshot_now),
        }
    undisturbed = sorted(a for a, r in agents.items() if r["remediation"] == "CONTINUE")
    patched = sorted(a for a, r in agents.items() if r["patch"] is not None)
    sentence = "Agent %s continues undisturbed; %s receive context patches." % (
        " and ".join(undisturbed) if undisturbed else "none",
        " and ".join(patched) if patched else "none")
    return {"agents": agents, "report": sentence}


def run_agents(registry, *, labels=None, proposed=None, shapes=None, workspaces=None,
               repo_path=None, since_sha=None, trigger=None, log=True, recover_context=True):
    """Assess each persistent agent checkpoint against the same current truth."""
    from .change_detector import detect_changes, map_changed_modules
    from .drift_detector import CATEGORIES, detect_agent
    from .patch import agent_patch
    from .registry import TRUTH
    from .remediation import revision2
    from .severity import WEIGHTS, evidence_bounds, explain

    labels, proposed, workspaces = labels or {}, proposed or {}, workspaces or {}
    if repo_path is not None:
        trigger = {**(trigger or {}), "git": detect_changes(repo_path, since_sha)}
    agents, peers, baselines = {}, [], {}
    with registry._lock:
        latest = registry.latest()
        current = registry.graph(TRUTH)
        if repo_path is not None:
            # Deleted modules may only be present in agents' observed versions.
            git_event = trigger["git"]
            git_event["modules"] = map_changed_modules(git_event, current, repo_path)
        for key in registry.agents():
            agent = registry.agent(key)
            if checkpoint := agent["checkpoint"]:
                graph = registry.graph(checkpoint["graph"])
                agent["observed_assumptions"] = checkpoint["assumptions"]
                peers.append((agent, graph, tuple(rdflib.URIRef(node) for node in checkpoint["assumptions"])))
            else:
                agents[key] = {
                    "agent": key, "checkpoint": None, "assessment": "indeterminate", "categories": [],
                    "path_severity": None, "severity": None, "patch": None, "remediation": "RE-BRIEF",
                    "decision_status": "deferred", "severity_bounds": evidence_bounds("indeterminate", None),
                    "diagnostics": ["No checkpoint is registered for this agent."],
                }
        for agent, snapshot, _ in peers:
            key = agent["agent_id"]
            version = agent["checkpoint"]["version"]
            if version not in baselines:
                baselines[version] = registry.graph("urn:truth-version:" + version)
            result = detect_agent(registry, agent, snapshot, baselines[version], current, latest, peers,
                                  proposed=proposed.get(key), shapes=shapes, workspace=workspaces.get(key),
                                  recover_context=recover_context)
            categories, state = result["categories"], result["assessment"]
            declared = labels.get(key, {})
            flags = {"conflicting_code": False, "targeted_fix_possible": True, "conflicting_drifts": False}
            flags.update({flag: declared[flag] for flag in flags.keys() & declared.keys()})
            if any(type(flag) is not bool for flag in flags.values()):
                raise ValueError(f"agent {key!r}: remediation flags must be booleans")
            if state == "affected":
                paths = [item["impact"] for item in result["findings"] if "impact" in item]
                directness = min([max(1, path["dependency_hops"]) for path in paths if not path["weak"]]
                                 or [max(2, path["dependency_hops"]) for path in paths] or [1])
                additive = (result["changes"]["additions"] and not
                            (result["changes"]["removals"] or result["changes"]["modifications"])
                            and all(item["kind"] != "breaking" for item in result["specification_changes"]))
                inputs = {"criticality": "normal",
                          "breakage": "signature" if result["api_breakage_evidence"] else
                          "additive" if additive else "cosmetic",
                          "directness": directness, "assumption": bool(result["invalidated_assumptions"]),
                          "constraint": bool(result["changed_constraints"] or "Intent Drift" in categories),
                          "conflicting": bool(result["assumption_conflicts"] or "Intent Drift" in categories)}
                origins = {"criticality": "heuristic default", "breakage": "heuristic from API predicate changes",
                           "directness": "graph dependency path", "assumption": "graph evidence",
                           "constraint": "heuristic from constraint changes or SHACL",
                           "conflicting": "graph or SHACL evidence"}
                if flags["conflicting_code"] and not inputs["conflicting"]:
                    inputs["conflicting"] = True
                    origins["conflicting"] = "caller-supplied (conflicting_code)"
                for factor in inputs.keys() & declared.keys():
                    inputs[factor] = declared[factor]
                    origins[factor] = "caller-supplied"
                result["severity"] = explain(inputs, origins, result["path_severity"], result["findings"])
            elif state == "unaffected":
                result["severity"] = {"score": 0.0, "category": "NONE", "weights": dict(WEIGHTS),
                                      "factors": {}, "contributions": {}, "evidence": []}
            else:
                result["severity"] = None

            kinds = {item["kind"] for item in result["specification_changes"]}
            spec_change = "breaking" if "breaking" in kinds else "additive" if kinds == {"additive"} else "unspecified"
            if spec_change == "unspecified" and "Spec Drift" in categories and not result["specification_changes"]:
                semantic_changes = [item for item in result["findings"] if item["category"] == "Spec Drift"]
                if semantic_changes and all(item["change"] == "Added" for item in semantic_changes):
                    spec_change = "additive"
            action = revision2(categories, result["path_severity"], assessment=state, spec_change=spec_change,
                               **flags)
            result["remediation"] = action
            result["decision_status"] = "deferred" if state == "indeterminate" else "decided"
            if recover_context and (state == "indeterminate" or not agent["checkpoint"]["complete"]):
                result["severity_bounds"] = evidence_bounds(state, result["severity"])
            result["remediation_inputs"] = flags
            result["patch"] = None
            if state == "affected":
                result["patch"] = agent_patch(key, categories, action, result["changes"],
                                              result["invalidated_assumptions"], latest["version"],
                                              findings=result["findings"], checkpoint=agent["checkpoint"],
                                              severity=result["severity"], truth_graph=latest["version_graph"],
                                              dependencies={"changed": result["changed_relationships"],
                                                            "new": result["new_dependencies"]},
                                              trigger=trigger)
                result["patch"]["remediation_inputs"] = flags
                if "severity_bounds" in result:
                    result["patch"]["severity_bounds"] = result["severity_bounds"]
            agents[key] = result
        if repo_path is not None:
            matches = [*git_event["modules"], *(item for baseline in baselines.values()
                       for item in map_changed_modules(git_event, baseline, repo_path))]
            unique = {(item["path"], item["module"], item["source"]): item for item in matches}
            git_event["modules"] = [unique[key] for key in sorted(unique)]
        report = {"ground_truth": latest, "definitions": dict(CATEGORIES), "trigger": trigger or {},
                  "agents": dict(sorted(agents.items()))}
        if log:
            report["event_id"] = registry.events.log("assessment", report)
        return report
