"""Run the real Revision 2 engine over fixed, independently labeled graph events."""

from __future__ import annotations

import json
import math
import random
from collections import defaultdict
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from rdflib import Graph, URIRef
from rdflib.namespace import RDF, SH
from rdflib.util import from_n3

from .assertions import CTX, evidence, observe, statement_of
from .contract_store import ContractStore
from .contract_validate import assertion_metadata_errors
from .drift import drift_detector, severity
from .drift.context_scope import scope_paths
from .drift.drift_pipeline import run_agents
from .drift.registry import ContextRegistry
from .evaluation_metrics import drift_metrics, ratio

TIME = "2026-01-01T00:00:00Z"
PREFIX = f"""@prefix ctx: <{CTX}> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
"""
COMMON = """
ctx:bookingTask a ctx:Task .
ctx:reportingTask a ctx:Task .
ctx:dispatchTask a ctx:Task .
ctx:gateway a ctx:Service .
ctx:reporting a ctx:CodeModule ; ctx:dependsOn ctx:feed .
ctx:feed a ctx:CodeModule ; ctx:dependsOn ctx:gateway .
ctx:dispatch a ctx:Service .
"""
AGENTS = {"booking": ("gateway", {"services/booking.xml", "runtime/settings.properties"}),
          "reporting": ("reporting", {"services/reporting.xml"}),
          "dispatch": ("dispatch", {"services/dispatch.xml"})}
METHODS = {
    "full_pipeline": ("proposed", None),
    "full_refresh": ("baseline", None),
    "file_change": ("baseline", None),
    "snapshot_only": ("baseline", "impact_traversal"),
    "without_semantic_extraction": ("baseline", "probabilistic_extraction"),
    "without_deterministic": ("ablation", "deterministic_extraction"),
    "without_probabilistic": ("ablation", "probabilistic_extraction"),
    "without_bridges": ("ablation", "bridge_relationships"),
    "without_agent_snapshots": ("ablation", "agent_snapshots"),
    "without_impact_traversal": ("ablation", "impact_traversal"),
    "without_severity": ("ablation", "severity_scoring"),
    "without_graduation": ("ablation", "graduated_remediation"),
}


def turtle(text):
    return Graph().parse(data=PREFIX + text, format="turtle")


def build_event(case, *, disabled=None):
    """Apply component removal to the same authored event and topology."""
    base = turtle(COMMON)
    stable, bridge = turtle(case.get("stable", "")), turtle(case.get("bridge", ""))
    semantic = case.get("semantic", False)
    snapshots = {}
    for phase in ("before", "after"):
        graph = Graph()
        if disabled != "deterministic_extraction":
            graph += base
        for part, role in ((stable, "mixed"), (turtle(case[phase]), "event"), (bridge, "bridge")):
            for triple in part:
                is_semantic = role == "bridge" or (role == "event" and semantic is True) or (
                    isinstance(semantic, list) and triple[0] in {CTX[value] for value in semantic})
                if disabled == "probabilistic_extraction" and is_semantic:
                    continue
                if disabled == "deterministic_extraction" and not is_semantic:
                    continue
                if disabled == "bridge_relationships" and role == "bridge":
                    continue
                graph.add(triple)
                path = case["files"][-1] if is_semantic else case["files"][0]
                location = f"{case['id']}/{phase if role == 'event' else role}"
                observe(graph, triple, evidence(CTX.BenchmarkSource, "urn:benchmark:source:" + path, TIME, 1.0,
                                                "probabilistic" if is_semantic else "deterministic", location))
        snapshots[phase] = graph
    return snapshots["before"], snapshots["after"]


def roots_only(graphs, profile):
    # Use the same registry and comparator with only declared anchors.
    return scope_paths([], profile)


def trace_finding(finding, graphs, snapshots, agent, proposed, shapes):
    if "statement" in finding:
        terms = tuple(from_n3(finding["statement"][part]["n3"]) for part in ("subject", "predicate", "object"))
        for row in finding["evidence"]:
            graph = graphs.get(row["graph"])
            record = URIRef(row["record"])
            if (graph is not None and terms in graph and statement_of(graph, record) == terms
                    and not assertion_metadata_errors(graph, record)):
                return True
        return False
    if finding["category"] == "Coordination Drift":
        data = finding["evidence"]
        owner = (URIRef(data["assumption"]), CTX.value, from_n3(data["value"]["n3"]))
        others = [(URIRef(peer["assumption"]), CTX.value, from_n3(peer["value"]["n3"])) for peer in data["peers"]]
        return (owner in graphs[snapshots[agent]] and
                any(row in graphs[snapshots[peer["agent"]]] for row, peer in zip(others, data["peers"])))
    if finding["category"] == "Intent Drift":
        return (proposed is not None and shapes is not None and
                (None, SH.targetNode, URIRef(finding["focus"])) in shapes and
                any((URIRef(node), RDF.type, CTX.DesignDecision) in graph
                    for graph in graphs.values() for node in finding["decisions"]))
    return False


def engine_run(case, completeness, method, timings, repeats, *, recover_context=True):
    disabled = METHODS[method][1]
    workload = f"{method}/{completeness}"
    before, after = build_event(case, disabled=disabled)
    with TemporaryDirectory(prefix="benchmark-drift-") as directory:
        store = ContractStore(Path(directory) / "quads")
        try:
            registry = ContextRegistry(store)
            project = registry.register_project("holdout", "Transit benchmark")
            registry.publish_ground_truth(before, "old", created_at=TIME)
            snapshots = {}
            for agent, (resource, _) in AGENTS.items():
                task = CTX[agent + "Task"]
                registry.register_agent(agent, agent, "benchmark", project=project, task=task,
                                        entities=[CTX[resource]],
                                        assumptions=[CTX[name] for name in case.get("assumptions", {}).get(agent, [])])
                options = {}
                if disabled == "agent_snapshots":
                    options.update(graph=before, context_version="old")
                elif completeness == "incomplete":
                    partial = Graph()
                    for row in before.triples((task, RDF.type, None)):
                        partial.add(row)
                    options.update(graph=partial, complete=False, context_version="old")
                snapshots[agent] = registry.checkpoint(agent, created_at=TIME, **options)["graph"]
            registry.publish_ground_truth(after, "new", created_at=TIME)
            if method == "full_refresh":
                def refresh_agents():
                    return [registry.checkpoint(agent, created_at=TIME) for agent in AGENTS]

                for _ in range(repeats):
                    timings.call("full_context_refresh", workload, refresh_agents)
                return simple_baseline(case, method)
            if case.get("proposed"):
                proposed, shapes = turtle(case["proposed"]), turtle(case["shape"])
            else:
                proposed, shapes = None, None

            def timed(stage, function):
                def invoke(*args, **kwargs):
                    return timings.call(stage, workload, function, *args, **kwargs)
                return invoke

            with ExitStack() as stack:
                traversal = roots_only if disabled == "impact_traversal" else drift_detector.scope_paths
                for module, member, stage, function in [
                    (drift_detector, "scope_paths", "impact_traversal", traversal),
                    (drift_detector, "compare_named", "snapshot_comparison", drift_detector.compare_named),
                    (severity, "explain", "severity_calculation", severity.explain),
                ]:
                    stack.enter_context(patch.object(module, member, timed(stage, function)))
                if disabled == "severity_scoring":
                    # Remove numeric severity and use one uniform path category for affected agents.
                    real_detector = drift_detector.detect_agent

                    def without_path_severity(*args, **kwargs):
                        result = real_detector(*args, **kwargs)
                        if result["assessment"] == "affected":
                            result["path_severity"] = "MEDIUM"
                        return result

                    stack.enter_context(patch.object(drift_detector, "detect_agent", without_path_severity))
                    stack.enter_context(patch.object(severity, "explain", return_value=None))
                if disabled == "graduated_remediation":
                    from .drift import remediation

                    def uniform_action(categories, category, *, assessment, **flags):
                        return "CONTINUE" if assessment == "unaffected" else "REFRESH"

                    stack.enter_context(patch.object(remediation, "revision2", uniform_action))
                results = [timings.call("drift_end_to_end", workload, run_agents, registry, log=False,
                                        proposed={"booking": proposed} if proposed is not None else None,
                                        shapes=shapes, recover_context=recover_context)["agents"] for _ in range(repeats)]
            graphs = {name: registry.graph(name) for name in {*snapshots.values(), "urn:truth-version:new"}}
            rows = {}
            for agent, result in results[0].items():
                score = (result["severity"] or {}).get("score")
                stable = None if score is None or repeats < 2 else all(
                    math.isclose((run[agent]["severity"] or {}).get("score", -1), score, abs_tol=1e-12, rel_tol=0)
                    for run in results[1:])
                findings = result.get("findings", [])
                rows[agent] = ({"assessment": result["assessment"], "categories": result["categories"],
                                "severity": result["path_severity"], "score": score,
                                "score_status": "heuristic-estimate" if result["assessment"] == "affected"
                                and score is not None else "measured-zero" if score == 0.0 else "unavailable",
                                "action": result["remediation"], "score_consistent": stable},
                               [trace_finding(item, graphs, snapshots, agent, proposed, shapes)
                                for item in findings], findings)
            return rows
        finally:
            store.close()


def simple_baseline(case, method):
    result = {}
    for agent, (_, files) in AGENTS.items():
        flagged = bool(case["files"]) if method == "full_refresh" else bool(files.intersection(case["files"]))
        result[agent] = ({"assessment": "affected" if flagged else "unaffected",
                          "categories": ["unspecified"] if flagged else [], "severity": None,
                          "score": None, "score_status": "unavailable", "score_consistent": None,
                          "action": "REFRESH" if flagged else "CONTINUE"}, [], [])
    return result


def benchmark(scenarios, labels, split, timings, repeats, seed, bootstrap):
    cases = json.loads(Path(scenarios).read_text(encoding="utf-8"))["cases"]
    gold = json.loads(Path(labels).read_text(encoding="utf-8"))
    if len({case["id"] for case in cases}) != len(cases) or set(gold["cases"]) != {case["id"] for case in cases}:
        raise ValueError("scenario and gold IDs must match exactly and be distinct")
    cases = [case for case in cases if case["split"] == split]
    if not cases:
        raise ValueError(f"no scenarios for {split}")
    rows = []
    for completeness in ("complete", "incomplete"):
        for case in cases:
            labels = {**gold["defaults"], **gold["cases"][case["id"]]}
            if set(labels) != AGENTS.keys():
                raise ValueError(f"{case['id']}: gold labels must cover every declared agent")
            outputs = {}
            for method, (_, disabled) in METHODS.items():
                if method == "file_change":
                    result = timings.call("baseline_decision", f"{method}/{completeness}", simple_baseline, case, method)
                elif disabled and disabled in outputs:
                    result = outputs[disabled]
                else:
                    result = engine_run(case, completeness, method, timings, repeats)
                    outputs[disabled] = result
                for agent, (prediction, traceability, findings) in result.items():
                    categories, sev, action = labels[agent]
                    rows.append({"case": case["id"], "agent": agent, "completeness": completeness, "method": method,
                                 "group": METHODS[method][0], "expected": {"categories": categories,
                                     "severity": sev, "action": action}, "prediction": prediction,
                                 "traceability": traceability, "findings": findings})
    groups = defaultdict(list)
    for row in rows:
        groups[row["method"], row["completeness"]].append(row)
    summaries = []
    for (method, completeness), group in groups.items():
        metrics = drift_metrics(group)
        # A case, not an individual agent, is the bootstrap sampling unit.
        by_case = [[row for row in group if row["case"] == case["id"]] for case in cases]
        rng = random.Random(seed)
        samples = defaultdict(list)
        for _ in range(bootstrap if len(cases) > 1 else 0):
            resampled = [row for cluster in rng.choices(by_case, k=len(by_case)) for row in cluster]
            for key, item in drift_metrics(resampled).items():
                if key != "counts" and item["value"] is not None:
                    samples[key].append(item["value"])
        for key, sequence in samples.items():
            values = sorted(sequence)
            metrics[key]["bootstrap95"] = [values[int((len(values)-1)*fraction)] for fraction in (.025, .975)]
            metrics[key]["bootstrap_valid_draws"] = len(values)
        scores = [row["prediction"]["score_consistent"] for row in group
                  if row["expected"]["categories"] and row["prediction"]["score_consistent"] is not None]
        metrics["severity_score_consistency"] = ratio(sum(scores), len(scores), interval=False)
        summaries.append({"method": method, "completeness": completeness, "group": METHODS[method][0],
                          "cases": len(cases), "agent_observations": len(group), "metrics": metrics,
                          "per_agent": {agent: drift_metrics([row for row in group if row["agent"] == agent])
                                        for agent in AGENTS}})
    return rows, summaries
