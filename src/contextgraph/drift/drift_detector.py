"""Revision 2 classification of independently scoped agent contexts."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import json
import re
import shutil
import subprocess

from rdflib import Literal, URIRef
from rdflib.namespace import PROV, RDF, RDFS, SH

from ..assertions import CTX, OBS, is_payload, statement_of
from .context_evidence import PartialContext
from .context_scope import RELATIONSHIPS, impact_category, scope_paths
from .registry import TRUTH
from .sparql_diff import compare_named, exact_changes, reconcile_blank_objects

CATEGORIES = {
    "Code Drift": "Agent A commits changes; Agent B still works against the old code.",
    "Spec Drift": "A human updates requirements mid-run and running agents are not informed.",
    "Environment Drift": "The runtime or toolchain changes while agents are working.",
    "Coordination Drift": "Two agents hold conflicting assumptions about the same thing.",
    "Intent Drift": "An agent's code violates a recorded design decision.",
}
_CODE = {CTX.CodeModule, CTX.API, CTX.Module, CTX.BuildModule, CTX.Service, CTX.JavaClass, CTX.JavaMethod}
_SPEC = {CTX.Specification, CTX.Requirement, CTX.Constraint, CTX.ComplianceRequirement, CTX.Contract,
         CTX.Clause, CTX.Policy, CTX.TechnicalRequirement, CTX.BusinessRule}
_API_FIELDS = {CTX.signature, CTX.parameter, CTX.returns, CTX.hasInputParam, CTX.hasOutputParam,
               CTX.contractVersion, CTX.apiEndpoint, CTX.apiMethod, CTX.returnType, CTX.hasParam}
_CONSTRAINT = {CTX.hasConstraint, CTX.constrains, CTX.hasRequirement, CTX.hasComplianceRequirement, CTX.recordsDecision}
_DEPENDENCY = {CTX.dependsOn, CTX.dependsOnAPI, CTX.usesEnvironment, CTX.invokesService,
               CTX.calls, CTX.optionalDependency, CTX.weakDependency}
_IGNORE = {CTX.contextVersion, CTX.validationStatus, CTX.currentCheckpoint, CTX.snapshotComplete,
           CTX.sourceRepository, CTX.charStart, CTX.charEnd, CTX.sourceText, CTX.documentEvidence}
_SIDE = {"HIGH": 3, "MEDIUM": 2, "LOW": 1, "NONE": 0}


def term(item):
    """Keep typed, language-tagged and resource RDF terms in JSON."""
    result = {"value": str(item), "n3": item.n3()}
    if isinstance(item, Literal):
        result.update(kind="literal", datatype=str(item.datatype) if item.datatype else None,
                      language=item.language)
    else:
        result["kind"] = "iri" if isinstance(item, URIRef) else "blank-node"
    return result


def triple_json(triple):
    return dict(zip(("subject", "predicate", "object"), map(term, triple)),
                n3=" ".join(value.n3() for value in triple) + " .")


def _paths_json(path):
    return {"severity": impact_category(path), "dependency_hops": path["hops"], "weak": path["weak"],
            "path": [{**triple_json(step[:3]), "direction": step[3]} for step in path["path"]]}


def _described(graph, scope):
    return {subject for subject in scope if any(graph.predicate_objects(subject))}


def _keep(graph):
    meta = set(graph.subjects(RDF.type, RDF.Statement)) | set(graph.subjects(RDF.type, OBS))
    meta.update(graph.subjects(RDF.type, CTX.ProbabilisticClaim))
    def keep(row):
        if row[0] in meta or row[1] in _IGNORE:
            return False
        if row[1] == CTX.sourceHash:
            return any(kind in _CODE for kind in graph.objects(row[0], RDF.type))
        return is_payload(row)
    return keep


def _evidence(triple, graph, graph_uri):
    result = []
    for node in graph.subjects(RDF.subject, triple[0]):
        if (node, RDF.type, RDF.Statement) not in graph or statement_of(graph, node) != triple:
            continue
        row = {"record": str(node), "graph": graph_uri}
        for name, pred in (("source", PROV.hadPrimarySource), ("time", PROV.atTime),
                           ("extractor", PROV.wasGeneratedBy), ("location", CTX.sourceLocation),
                           ("confidence", CTX.confidence), ("fact_type", CTX.factType)):
            value = graph.value(node, pred)
            if value is not None:
                row[name] = str(value)
        result.append(row)
    return sorted(result, key=lambda row: row["record"])


def _subjects_and_paths(snapshot, current, baseline, agent):
    previous = {**agent, **agent["checkpoint"]["declared_scope"]}
    old = scope_paths([snapshot], previous)
    expected = scope_paths([baseline], previous)
    latest = scope_paths([current], agent)
    scope = set(old) | set(expected) | set(latest)

    def best(node):
        entries = [source[node] for source in (latest, old, expected) if node in source]
        return min(entries, key=lambda path: (path["weak"], path["hops"], len(path["path"])))

    scope_changed = any(previous[key] != agent[key]
                        for key in agent["checkpoint"]["declared_scope"])
    comparable = scope_paths([baseline], agent) if scope_changed else expected
    return scope, {node: best(node) for node in scope}, latest, comparable, scope_changed


def _category(triple, types):
    s, p, o = triple
    classes = types[s]
    # A code module's outgoing service/API dependency remains code context.
    if CTX.Environment in classes or p == CTX.usesEnvironment:
        return "Environment Drift"
    if CTX.Assumption in classes or p == CTX.assumes:
        return None  # Semantic conflicts need explicit value evidence.
    if classes & _SPEC or p in (_CONSTRAINT - {CTX.recordsDecision}) or p == CTX.supersedes:
        return "Spec Drift"
    if classes & _CODE or p in _DEPENDENCY:
        return "Code Drift"
    # A design record can change the specification. Intent still needs SHACL.
    if CTX.DesignDecision in classes or p in {CTX.recordsDecision, CTX.supports}:
        return "Spec Drift"
    return None


def _signature(triple, types):
    return (triple[1] in _API_FIELDS or (triple[1] == RDF.type and triple[2] == CTX.API)
            or bool(types[triple[0]] & {CTX.API}) and triple[1] == CTX.hasVersion
            or CTX.Contract in types[triple[0]] and triple[1] == CTX.hasClause
            or CTX.Clause in types[triple[0]] and triple[1] in {RDFS.label, CTX.clauseType})


def _spec_comparison(graph, new, old):
    def requirements(spec):
        return {str(graph.value(node, CTX.sourceIdentifier) or node):
                tuple(frozenset(graph.objects(node, predicate)) for predicate in
                      (CTX.requirementText, CTX.earsCategory, CTX.implementedBy, CTX.dependsOn))
                for node in graph.objects(spec, CTX.contains)}
    previous, active = requirements(old), requirements(new)
    added, removed = active.keys() - previous.keys(), previous.keys() - active.keys()
    modified = {key for key in active.keys() & previous.keys() if active[key] != previous[key]}
    obligations = (CTX.hasConstraint, CTX.assumes, CTX.dependsOn, CTX.applicableComponent)
    policy = [str(p) for p in obligations if set(graph.objects(old, p)) != set(graph.objects(new, p))]
    kind = "breaking" if modified or removed or policy else "additive" if added else "unspecified"
    return {"new": str(new), "old": str(old), "kind": kind, "added": sorted(added),
            "removed": sorted(removed), "modified": sorted(modified), "changed_scope": policy}


def _assumptions(graph, nodes, *, strict=False):
    for node in nodes:
        if strict and not _resolved_assumption(graph, node):
            continue
        about = graph.value(node, CTX.about)
        key = graph.value(node, CTX.assumptionKey) or Literal("value")
        if isinstance(about, URIRef):
            for value in graph.objects(node, CTX.value):
                yield (about, key), node, value


def _resolved_assumption(graph, node):
    about = set(graph.objects(node, CTX.about))
    return (len(about) == 1 and all(isinstance(value, URIRef) for value in about)
            and all(len(set(graph.objects(node, pred))) == 1 for pred in (CTX.assumptionKey, CTX.value)))


def _coordination(agent, own, current, peers, invalidations, *, strict=False):
    by_key = defaultdict(list)
    for peer, graph, roots in peers:
        if peer["agent_id"] != agent["agent_id"] and peer["project"] == agent["project"]:
            for key, node, value in _assumptions(graph, roots, strict=strict):
                by_key[key].append((peer["agent_id"], node, value))
    authoritative = defaultdict(set)
    canonical_nodes = current.objects(URIRef(agent["project"]), CTX.canonicalAssumption)
    for key, _, value in _assumptions(current, canonical_nodes, strict=strict):
        authoritative[key].add(value)
    observed = list(_assumptions(own, map(URIRef, agent["observed_assumptions"]), strict=strict))
    findings, conflicts = [], []
    for key, node, value in observed:
        canonical = authoritative[key]
        if len(canonical) == 1 and value in canonical:
            continue
        others = [(other, witness, compared) for other, witness, compared in by_key[key] if compared != value]
        if not others:
            continue
        conflict = {"assumption": str(node), "about": str(key[0]), "key": str(key[1]), "value": term(value),
                    "canonical_values": [term(entry) for entry in sorted(canonical, key=lambda item: item.n3())],
                    "peers": [{"agent": other, "assumption": str(witness), "value": term(compared)}
                              for other, witness, compared in others]}
        conflicts.append(conflict)
        if len(canonical) == 1 and value not in canonical:
            invalidations.append({"assumption": str(node), "reason": "disagrees with the canonical assumption",
                                  "evidence": conflict})
        findings.append({"category": "Coordination Drift", "message": f"Conflicting assumptions about {key[0]}.",
                         "evidence": conflict})
    return findings, conflicts


def _intent(snapshot, proposed, truth, shapes, paths, agent, *, partial=None):
    if proposed is None or shapes is None:
        return []
    from pyshacl import validate

    paths = {**scope_paths([proposed], agent), **paths} if partial is None else partial.new
    keep = _keep(proposed)
    changed = set(snapshot) ^ set(proposed)
    targets = {s for s, p, o in changed if s in paths and keep((s, p, o))
               and any((s, RDF.type, kind) in proposed or (s, RDF.type, kind) in truth for kind in _CODE)}
    decisions = {}
    for target in targets:
        linked = (set(truth.subjects(CTX.constrains, target))
                  | {decision for req in set(truth.subjects(CTX.implementedBy, target)) |
                     set(proposed.subjects(CTX.implementedBy, target))
                     for decision in truth.subjects(CTX.supports, req)})
        if partial:
            linked &= {decision for decision in linked if
                       (decision, CTX.constrains, target) in truth
                       and partial.new_edge((decision, CTX.constrains, target))[0] == "confirmed"
                       or any(partial.new_edge((decision, CTX.supports, req))[0] == "confirmed"
                              and (req, CTX.implementedBy, target) in truth
                              for req in truth.objects(decision, CTX.supports))}
        approved = sorted(str(d) for d in linked if (d, RDF.type, CTX.DesignDecision) in truth)
        if approved:
            decisions[target] = approved
    if not decisions:
        return []
    _, results, _ = validate(proposed, shacl_graph=shapes, inference="none",
                              focus_nodes=[str(node) for node in decisions], advanced=False)
    violations = []
    for result in results.subjects(RDF.type, SH.ValidationResult):
        focus = results.value(result, SH.focusNode)
        if focus not in decisions or results.value(result, SH.resultSeverity) != SH.Violation:
            continue
        violations.append({"category": "Intent Drift", "message": str(results.value(result, SH.resultMessage)),
                           "focus": str(focus), "decisions": decisions[focus],
                           "shape": str(results.value(result, SH.sourceShape)),
                           "path": str(results.value(result, SH.resultPath) or ""),
                           "impact": _paths_json(paths[focus])})
    return violations


def _stale_references(workspace, symbols):
    """Use ripgrep's literal matching, with explicit diagnostics for unavailable scanning."""
    if not symbols or workspace is None:
        return [], []
    if not Path(workspace).is_dir() or shutil.which("rg") is None:
        return [], ["stale-symbol scan requires a readable workspace directory and ripgrep"]
    try:
        proc = subprocess.run(["rg", "--json", "--fixed-strings", "--word-regexp", *[arg for symbol in symbols
                               for arg in ("-e", symbol)], "."], cwd=workspace, capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=10)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [], [f"workspace scan failed ({type(exc).__name__})"]
    matches = []
    for line in proc.stdout.splitlines():
        item = json.loads(line)
        if item["type"] == "match":
            data = item["data"]
            filename = data["path"].get("text")
            matches.append({"path": filename.replace(chr(92), "/") if filename else filename,
                            "line": data["line_number"],
                            "symbols": [match["match"].get("text") for match in data["submatches"]]})
    matches.sort(key=lambda row: (row["path"] or "", row["line"], row["symbols"]))
    return matches, [f"ripgrep returned status {proc.returncode}"] if proc.returncode > 1 else []


def _finding(category, change, triple, path, snapshot, current, checkpoint, version):
    message = f"{change}: {triple[0]} {triple[1]}."
    return {"category": category, "message": message, "change": change,
            "statement": triple_json(triple), "impact": _paths_json(path),
            "evidence": _evidence(triple, current, version) + _evidence(triple, snapshot, checkpoint),
            "source_graphs": [version, checkpoint]}


def detect_agent(registry, agent, snapshot, baseline, current, latest, peers, *, proposed=None,
                 shapes=None, workspace=None, recover_context=True):
    """Compare one checkpoint against canonical truth using its declared task scope."""
    checkpoint = agent["checkpoint"]
    scope, paths, latest_paths, expected, scope_changed = _subjects_and_paths(snapshot, current, baseline, agent)
    keep_current, keep_old = _keep(current), _keep(snapshot)
    added, removed = compare_named(registry.store, str(TRUTH), checkpoint["graph"], scope)
    added, removed = reconcile_blank_objects(added, removed, current, snapshot)
    added, removed = {row for row in added if keep_current(row)}, {row for row in removed if keep_old(row)}
    coverage = set(map(URIRef, checkpoint["coverage"]))
    newly_reachable = set(latest_paths) - expected.keys()
    unknown = {row for row in added if row in baseline and row[0] not in newly_reachable
               and (not checkpoint["complete"] or row[0] not in coverage)}
    added -= unknown
    partial = None
    if not checkpoint["complete"]:
        keep_baseline = _keep(baseline)
        for subject in scope:
            unknown.update(row for row in baseline.triples((subject, None, None))
                           if keep_baseline(row) and row not in snapshot and row not in current)
        if recover_context:
            partial = PartialContext(agent, snapshot, baseline, current, scope, paths, keep_old, keep_baseline)
            unknown -= partial.recovered
            added -= partial.recovered
            removed.update(row for row in partial.recovered if row not in current)
            added, removed = partial.partition(added, removed)
            unknown.update(partial.unknown)

    types = defaultdict(set)
    for graph in (snapshot, current):
        for subject in scope:
            types[subject].update(graph.objects(subject, RDF.type))
    if partial:
        for subject, predicate, value in partial.recovered:
            if predicate == RDF.type:
                types[subject].add(value)
    delta = exact_changes(added, removed)
    key = lambda row: tuple(value.n3() for value in row)
    findings, specs, invalidations = [], [], []
    old_signature = []
    for label, table in (("Added", added), ("Removed", removed)):
        for triple in sorted(table, key=key):
            subject, predicate, target = triple
            category = _category(triple, types)
            if category:
                prior = label == "Removed" and partial and triple in partial.recovered
                path = paths[subject]
                if partial:
                    preferred, other = (partial.old, partial.new) if label == "Removed" else (partial.new, partial.old)
                    path = preferred[subject] if subject in preferred else other[subject]
                finding = _finding(category, label, triple, path, baseline if prior else snapshot, current,
                                   partial.version if prior else checkpoint["graph"], latest["version_graph"])
                if prior:
                    finding["recovered_from_version"] = partial.version
                if partial:
                    for entry, step in zip(finding["impact"]["path"][1:], path["path"][1:]):
                        entry["evidence"] = (_evidence(step[:3], snapshot, checkpoint["graph"])
                                             + _evidence(step[:3], baseline, partial.version)
                                             + _evidence(step[:3], current, latest["version_graph"]))
                findings.append(finding)
            if label == "Removed" and _signature(triple, types):
                old_signature.append(triple)
            if label == "Added" and predicate == CTX.supersedes and CTX.Specification in types[subject]:
                specs.append(_spec_comparison(current, subject, target))
            if CTX.Assumption in types[subject] and (
                (label == "Removed" and predicate in {RDF.type, CTX.value}) or
                (label == "Added" and predicate == CTX.assumptionStatus and str(target) == "invalidated")
            ):
                invalidation = _finding("Coordination Drift" if CTX.assumptionStatus == predicate else None,
                                         label, triple, paths[subject], snapshot, current,
                                         checkpoint["graph"], latest["version_graph"])
                invalidations.append({"assumption": str(subject), "reason": "recorded assumption changed",
                                      "evidence": invalidation})
    coordination, conflicts = _coordination(agent, snapshot, current, peers, invalidations,
                                            strict=partial is not None)
    intent = _intent(snapshot, proposed, current, shapes, paths, agent, partial=partial)
    if partial:
        partial.report["unresolved_assumptions"] = sorted(value for value in agent["observed_assumptions"]
                                                          if not _resolved_assumption(snapshot, URIRef(value)))
    findings += coordination + intent

    dependency_paths = partial.new if partial else latest_paths
    changed_deps = [{"statement": triple_json(row), "impact": _paths_json(dependency_paths[row[0]])}
                    for row in sorted(added, key=key) if row[1] in _DEPENDENCY and row[0] in dependency_paths]
    for subject in sorted(newly_reachable):
        if subject not in dependency_paths:
            continue
        path = dependency_paths[subject]
        if path["hops"] and _described(current, [subject]):
            changed_deps.append({"resource": str(subject), "impact": _paths_json(path)})
    changed_constraints = [triple_json(row) for row in sorted(added | removed, key=key)
                           if row[1] in _CONSTRAINT or CTX.Constraint in types[row[0]]]
    changed_relationships = [triple_json(row) for row in sorted(added | removed, key=key)
                             if row[1] in RELATIONSHIPS]
    changed_specs = [triple_json(row) for row in sorted(added | removed, key=key)
                     if _category(row, types) == "Spec Drift"]

    # Coordination is classified only for actual disagreement between agents.
    # A changed assumption alone remains actionable evidence about its owner;
    # retain it as indeterminate if no proposal category is demonstrated.
    stale_symbols = sorted({str(row[2]) for row in old_signature if isinstance(row[2], Literal)
                            and re.fullmatch(r"[A-Za-z_]\w*(?:\.\w+)*", str(row[2]))})
    scans, diagnostics = _stale_references(workspace, stale_symbols)
    categories = [category for category in CATEGORIES if any(item["category"] == category for item in findings)]
    state = "affected" if categories else (
        "indeterminate" if scope_changed or not checkpoint["complete"] or unknown or added or removed else "unaffected")
    category = max((item["impact"]["severity"] if "impact" in item else "HIGH" for item in findings),
                   key=_SIDE.get, default="NONE")
    return {
        "agent": agent["agent_id"], "checkpoint": checkpoint, "assessment": state,
        "categories": categories, "findings": findings, "specification_changes": specs,
        "changed_specification_facts": changed_specs, "invalidated_assumptions": invalidations,
        "assumption_conflicts": conflicts, "changed_constraints": changed_constraints,
        "changed_relationships": changed_relationships, "new_dependencies": changed_deps,
        "uncertain_facts": [triple_json(row) for row in sorted(unknown, key=key)],
        "assessment_evidence": {"compared_subjects": sorted(map(str, scope)), "scope_changed": scope_changed,
                                "additions": len(added), "removals": len(removed), "uncertain": len(unknown),
                                **({"dependencies": partial.report,
                                    "retrieved_facts": len(partial.recovered)} if partial else {})},
        "api_breakage_evidence": [triple_json(row) for row in old_signature],
        "stale_symbol_references": scans, "diagnostics": diagnostics,
        "path_severity": category if state != "indeterminate" else None,
        "changes": {
            "additions": [triple_json(row) for row in delta["additions"]],
            "removals": [triple_json(row) for row in delta["removals"]],
            "modifications": [{"old": triple_json((s, p, old)), "new": triple_json((s, p, new))}
                              for s, p, old, new in delta["modifications"]],
        },
    }
