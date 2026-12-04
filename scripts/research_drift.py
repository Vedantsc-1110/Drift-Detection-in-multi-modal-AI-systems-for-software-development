"""Held-out detector and recovery policy comparisons."""

from __future__ import annotations

from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter_ns
from unittest.mock import patch

from rdflib import Literal, URIRef
from rdflib.compare import to_canonical_graph
from rdflib.namespace import RDF

from contextgraph.assertions import CTX, is_payload
from contextgraph.benchmark_drift import AGENTS, TIME, build_event, engine_run, simple_baseline
from contextgraph.contract_store import ContractStore
from contextgraph.drift import drift_detector
from contextgraph.drift.context_scope import scope_paths
from contextgraph.drift.drift_pipeline import run_agents
from contextgraph.drift.registry import ContextRegistry
from contextgraph.drift.remediation import remediate
from contextgraph.evaluation_metrics import drift_metrics, ratio

BASELINES = ("restart_all", "file_change", "untyped", "typed_ungraded", "complete")
ACTIONS = {"CONTINUE": 0, "REFRESH": 1, "RE-BRIEF": 2, "RE-PLAN": 3, "ROLLBACK": 4, "RESTART": 5}


def untyped(graphs, profile):
    discovered = scope_paths([], profile)
    frontier = list(sorted(discovered))
    while frontier:
        node = frontier.pop(0)
        path = discovered[node]
        moves = set()
        for graph in graphs:
            for row in graph.triples((node, None, None)):
                if is_payload(row) and row[1] != RDF.type and isinstance(row[2], URIRef):
                    moves.add((row[2], (*row, "forward")))
            for row in graph.triples((None, None, node)):
                if is_payload(row) and row[1] != RDF.type and isinstance(row[0], URIRef):
                    moves.add((row[0], (*row, "reverse")))
        for other, edge in sorted(moves):
            if other not in discovered:
                discovered[other] = {"hops": path["hops"] + 1, "weak": False,
                                     "path": [*path["path"], edge]}
                frontier.append(other)
    return discovered


def holdout(directory):
    source = json.loads((directory / "drift_scenarios.json").read_text(encoding="utf-8"))
    gold = json.loads((directory / "drift_gold.json").read_text(encoding="utf-8"))
    cases = [case for case in source["cases"] if case["split"] == "held-out"]
    additions = json.loads(Path(__file__).with_name("research_drift_cases.json").read_text(encoding="utf-8"))
    for case in additions:
        gold["cases"][case["id"]] = case.pop("expected")
        cases.append(case)
    return [(case, {**gold["defaults"], **gold["cases"][case["id"]]}) for case in cases]


def remediation_trial(expected, predicted, case_id, agent):
    """Run a deterministic toy task with a reusable draft and a versioned requirement.

    Work units are operations on a checked task fixture. There are no LLM calls
    or agent output claims in this comparison.
    """
    work = ["inputs", "outline", "implementation", "validation", "package"]
    saved = {"CONTINUE": 5, "REFRESH": 5, "RE-BRIEF": 5, "RE-PLAN": 2, "ROLLBACK": 1, "RESTART": 0}
    action = predicted["action"]
    preserved = saved.get(action, 5)
    def render(unit, version):
        return sha256(f"{case_id}:{agent}:{unit}:{version}".encode()).hexdigest()

    artifact = [render(unit, "old") for unit in work]
    context = {name: render(name, "old") for name in ("facts", "brief")}
    start = perf_counter_ns()
    for i in range(preserved, len(work)):
        artifact[i] = render(work[i], "new")
    if ACTIONS[action] >= ACTIONS["REFRESH"]:
        context["facts"] = render("facts", "new")
    if ACTIONS[action] >= ACTIONS["RE-BRIEF"]:
        context["brief"] = render("brief", "new")
    redo_ms = (perf_counter_ns() - start) / 1e6
    completed = predicted["assessment"] != "indeterminate"
    checks = [all(artifact[i] == render(work[i], "new") for i in range(saved[expected], len(work)))]
    if ACTIONS[expected] >= ACTIONS["REFRESH"]:
        checks.append(context["facts"] == render("facts", "new"))
    if ACTIONS[expected] >= ACTIONS["RE-BRIEF"]:
        checks.append(context["brief"] == render("brief", "new"))
    repaired = completed and all(checks)
    return {"completed": completed, "output_correct": repaired, "preserved_units": preserved,
            "prior_work_units": len(work), "recomputed_units": len(work) - preserved,
            "wasted_recompute_units": max(0, saved[expected] - preserved),
            "redo_ms": redo_ms, "restarted": action == "RESTART", "artifact_sha256": sha256(
                ("".join(artifact) + "".join(context.values())).encode()).hexdigest()}


def compare(directory, timings):
    rows = []
    for case, gold in holdout(directory):
        for method in BASELINES:
            if method in {"restart_all", "file_change"}:
                predictions = simple_baseline(case, "full_refresh" if method == "restart_all" else method)
            elif method == "untyped":
                with patch.object(drift_detector, "scope_paths", untyped):
                    predictions = engine_run(case, "complete", "full_pipeline", timings, 1)
            else:
                engine = "without_graduation" if method == "typed_ungraded" else "full_pipeline"
                predictions = engine_run(case, "complete", engine, timings, 1)
            for agent, (prediction, witnesses, _) in predictions.items():
                if method == "restart_all":
                    prediction["action"] = "RESTART"
                categories, severity, action = gold[agent]
                rows.append({"case": case["id"], "agent": agent, "method": method,
                             "prediction": prediction, "traceability": witnesses,
                             "expected": {"categories": categories, "severity": severity, "action": action},
                             "toy_recovery": remediation_trial(action, prediction, case["id"], agent)})
        print(f"drift {case['id']}", flush=True)
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["method"]].append(row)
    summaries = {}
    for method, group in grouped.items():
        tasks = [row["toy_recovery"] for row in group]
        summaries[method] = {"drift": drift_metrics(group),
                             "toy_workload": {key: sum(row[key] for row in tasks) for key in
                                              ("recomputed_units", "wasted_recompute_units", "redo_ms")},
                             "restart_reduction": ratio(sum(not row["restarted"] for row in tasks), len(tasks)),
                             "task_completion": ratio(sum(row["completed"] for row in tasks), len(tasks)),
                             "output_correctness": ratio(sum(row["output_correct"] for row in tasks), len(tasks)),
                             "preserved_work": ratio(sum(row["preserved_units"] for row in tasks),
                                                      sum(row["prior_work_units"] for row in tasks))}
    thresholds = [{"case": row["case"], "agent": row["agent"],
                   "action": remediate(row["prediction"]["score"]) if row["prediction"]["score"] is not None else None,
                   "expected": row["expected"]["action"]} for row in grouped["complete"]]
    return {"origin": "synthetic-authored", "rows": rows, "summaries": summaries,
            "proposal_numeric_threshold_replay": {
                "rows": thresholds, "accuracy": ratio(sum(row["action"] == row["expected"] for row in thresholds),
                                                       len(thresholds))}}


def canonical_graph_hash(graph):
    from rdflib import Graph

    normalized = Graph()
    for row in graph:
        if str(row[1]) not in {"http://www.w3.org/ns/prov#atTime",
                              "http://www.w3.org/ns/prov#generatedAtTime",
                              "http://context.example.org/generatedAtTime"}:
            normalized.add(row)
    lines = sorted(" ".join(term.n3() for term in row) + " ." for row in to_canonical_graph(normalized))
    return sha256("\n".join(lines).encode("utf-8")).hexdigest()


def verdict_digest(result):
    fields = ("assessment", "categories", "path_severity", "remediation", "changes", "api_breakage_evidence")
    verdict = {agent: {field: row[field] for field in fields} for agent, row in result["agents"].items()}
    return sha256(json.dumps(verdict, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def local_latency(directory, cases_dir, timings, repeats, hash_repeats):
    case = next(case for case, _ in holdout(cases_dir) if case["id"] == "signature")
    hashes, sizes = [], {}
    for target in (500, 2500, 10000):
        before, after = build_event(case)
        for graph in (before, after):
            for number in range(target - len(graph)):
                graph.add((CTX[f"unrelated-{number}"], CTX.value, Literal(number)))
        store = ContractStore(directory / f"drift-{target}")
        try:
            registry = ContextRegistry(store)
            project = registry.register_project("research", "Research")
            registry.publish_ground_truth(before, "old", created_at=TIME)
            for agent_id, (root, _) in AGENTS.items():
                registry.register_agent(agent_id, agent_id, "research", project=project,
                                        task=CTX[agent_id + "Task"], entities=[CTX[root]])
                registry.checkpoint(agent_id, created_at=TIME)
            registry.publish_ground_truth(after, "next", created_at=TIME)
            stored = len(registry.graph("urn:truth-version:next"))
            sizes[target] = {"raw_triples": len(after), "published_triples": stored}
            for _ in range(hash_repeats if target == 500 else repeats):
                result = timings.call("local_drift", str(target), run_agents, registry, log=False)
                if target == 500:
                    hashes.append(verdict_digest(result))
        finally:
            store.close()
    return {"verdict_hashes": hashes, "identical": len(set(hashes)) == 1, "sizes": sizes}
