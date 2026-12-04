"""Replay the original experiment and compare both detectors under controlled omissions."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import platform
from pathlib import Path
import random
import statistics
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from rdflib import Graph, Literal
from rdflib.namespace import RDF, RDFS

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from contextgraph.assertions import CTX, evidence, observe
from contextgraph.benchmark_drift import engine_run
from contextgraph.contract_store import ContractStore
from contextgraph.drift.drift_pipeline import run_agents
from contextgraph.drift.registry import ContextRegistry
from contextgraph.evaluation_metrics import Timings, drift_metrics, ratio

DATA = ROOT / "evaluation" / "system"
RECORDS = DATA / "incomplete_context_cases.json"
LEVELS = (0, 10, 25, 50, 75)
PATTERNS = ("random", "critical", "artifact")
TIME = "2026-01-01T00:00:00Z"


def fixture(case):
    identifier, root_kind, route, name, modality, change, category, action, *bridge = case
    old, critical, partition = Graph(), [], defaultdict(list)
    task, service, target = CTX.holdoutTask, CTX.holdoutService, CTX["holdout/" + name]
    root = task if root_kind == "task" else service

    def add(row, artifact, *, essential=False):
        old.add(row)
        partition[artifact].append(row)
        if essential:
            critical.append(row)
        return row

    add((task, RDF.type, CTX.Task), "task")
    if root == service:
        add((service, RDF.type, CTX.Service), "xml")
    kind = {"pdf": CTX.Policy, "docx": CTX.Requirement, "legal": CTX.Clause,
            "financial": CTX.Filing, "yaml": CTX.Environment}.get(modality, CTX.Service)
    add((target, RDF.type, kind), modality)
    field = RDFS.label if change == "label" else CTX[change or "signature"]
    changed = add((target, field, Literal("original(" + identifier + ")")), modality, essential=True)

    tail = root
    edges = route.split()
    for index, edge in enumerate(edges):
        node = target if index == len(edges) - 1 else CTX[f"holdout/link{index}"]
        if node != target:
            add((node, RDF.type, CTX.Service), "java")
        row = (node, CTX[edge[:-1]], tail) if edge.endswith("^") else (tail, CTX[edge], node)
        if bridge == ["candidate"]:
            proof = observe(old, row, evidence(CTX.HoldoutExtractor, "urn:holdout:source", TIME,
                            .42, "probabilistic", "page 2", supportType="INDIRECT"), materialized=False)
            old.add((proof, CTX.bridgeStatus, Literal("candidate")))
        else:
            add(row, modality if bridge else "workflow", essential=True)
            if bridge == ["verified"]:
                proof = observe(old, row, evidence(CTX.HoldoutExtractor, "urn:holdout:source", TIME,
                                1.0, "deterministic", "page 2"))
                old.add((proof, CTX.bridgeStatus, Literal("verified")))
        tail = node
    if identifier == "export-cycle":
        add((target, CTX.dependsOn, task), "java")

    # Unchanged facts make the severity-critical rows a minority of the snapshot.
    for number, artifact in enumerate(("xml", "pdf", "java", "workflow", "financial")):
        for node in (root, target):
            for item in range(2):
                add((node, CTX[f"holdoutProperty{number}_{item}"], Literal(f"{artifact} {item}")), artifact)
    new = Graph()
    for row in old:
        new.add(row)
    if change:
        new.remove(changed)
        new.add((target, field, Literal("updated(" + identifier + ")")))
    return old, new, sorted(critical, key=lambda row: (row != changed, row)), partition


def mask(old, critical, partition, target_artifact, pattern, level, seed):
    rng = random.Random(seed)
    rows = sorted({row for group in partition.values() for row in group})
    budget = round(len(rows) * level / 100)
    if pattern == "critical":
        remaining = [row for row in rows if row not in critical]
        rng.shuffle(remaining)
        order = critical + remaining
    elif pattern == "artifact":
        artifacts = sorted(partition)
        rng.shuffle(artifacts)
        artifacts.remove(target_artifact)
        artifacts.insert(0, target_artifact)
        order = [row for artifact in artifacts for row in sorted(partition[artifact])]
    else:
        order = rows
        rng.shuffle(order)
    removed = set(order[:budget])
    graph = Graph()
    # Remove a statement's provenance with the statement. Keep surviving evidence.
    records = {node for s, p, o in removed for node in old.subjects(RDF.subject, s)
               if (node, RDF.predicate, p) in old and (node, RDF.object, o) in old}
    for row in old:
        if row not in removed and row[0] not in records:
            graph.add(row)
    return graph, len(removed), len(rows)


def replay(case, seed, temporary):
    old, new, critical, partition = fixture(case)
    store = ContractStore(temporary / case[0])
    try:
        registry = ContextRegistry(store)
        project = registry.register_project("holdout", "Cold-chain holdout")
        registry.publish_ground_truth(old, "original", created_at=TIME)
        registry.register_agent("agent", "Agent", "holdout", project=project, task=CTX.holdoutTask,
                                services=[CTX.holdoutService] if case[1] == "service" else [])
        registry.publish_ground_truth(new, "changed", created_at=TIME)
        for pattern_index, pattern in enumerate(PATTERNS):
            for level_index, level in enumerate(LEVELS):
                snapshot, removed, total = mask(old, critical, partition, case[4], pattern, level, seed)
                registry.checkpoint("agent", graph=snapshot, complete=level == 0,
                                    context_version="original", created_at=TIME)
                # Alternate order to lessen systematic warm-cache bias.
                order = (False, True) if (seed + pattern_index + level_index) % 2 else (True, False)
                for recover in order:
                    start = perf_counter_ns()
                    try:
                        assessment = run_agents(registry, log=False, recover_context=recover)["agents"]["agent"]
                        prediction = {"assessment": assessment["assessment"], "categories": assessment["categories"],
                                      "action": assessment["remediation"], "severity": assessment["path_severity"]}
                        recovered = assessment["assessment_evidence"].get("retrieved_facts", 0)
                        bounds = assessment.get("severity_bounds")
                        error = None
                    except Exception as exc:
                        error = f"{type(exc).__name__}: {exc}"
                        prediction = {"assessment": "indeterminate", "categories": [], "action": None, "severity": None}
                        recovered = 0
                        bounds = None
                    milliseconds = (perf_counter_ns() - start) / 1_000_000
                    yield {"case": case[0], "pattern": pattern, "level": level,
                           "removed_payload": removed, "total_payload": total, "retrieved_facts": recovered,
                           "method": "improved" if recover else "original", "prediction": prediction,
                           "severity_bounds": bounds,
                           "expected": {"categories": [case[6]] if case[6] else [], "action": case[7], "severity": None},
                           "traceability": [], "milliseconds": milliseconds, "error": error}
    finally:
        store.close()


def summarize(rows):
    metrics = drift_metrics(rows)
    counts = metrics["counts"]
    decided = [row for row in rows if row["prediction"]["assessment"] != "indeterminate"]
    def correct(row):
        return (row["prediction"]["action"] == row["expected"]["action"]
                and set(row["prediction"]["categories"]) == set(row["expected"]["categories"]))
    times = sorted(row["milliseconds"] for row in rows)
    return {key: metrics[key] for key in ("precision", "recall", "f1", "false_positive_rate",
                                         "false_negative_rate", "decision_coverage")} | {
        "counts": counts, "failures": sum(row["error"] is not None for row in rows),
        "decided_accuracy": ratio(sum(map(correct, decided)), len(decided)),
        "overall_remediation_accuracy": ratio(sum(row["prediction"]["action"] == row["expected"]["action"]
                                                   for row in decided), len(rows)),
        "unnecessary_restart_rate": ratio(sum(row["prediction"]["action"] == "RESTART"
                                              and row["expected"]["action"] != "RESTART" for row in rows), len(rows)),
        "latency_ms": {"median": statistics.median(times), "p95": statistics.quantiles(
            times, n=100, method="inclusive")[94] if len(times) > 1 else times[0]},
    }


def original_replay():
    cases = json.loads((DATA / "drift_scenarios.json").read_text(encoding="utf-8"))["cases"]
    gold = json.loads((DATA / "drift_gold.json").read_text(encoding="utf-8"))
    summaries = {}
    for completeness in ("complete", "incomplete"):
        rows = []
        for case in cases:
            if case["split"] != "held-out":
                continue
            labels = {**gold["defaults"], **gold["cases"][case["id"]]}
            result = engine_run(case, completeness, "full_pipeline", Timings(), 1, recover_context=False)
            for agent, (prediction, witnesses, _) in result.items():
                cats, severity, action = labels[agent]
                rows.append({"expected": {"categories": cats, "severity": severity, "action": action},
                             "prediction": prediction, "traceability": witnesses})
        summaries[completeness] = drift_metrics(rows)
    return summaries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=1024)
    parser.add_argument("--output", type=Path, default=DATA / "incomplete_context_results.json")
    parser.add_argument("--reproduce-original-only", action="store_true")
    args = parser.parse_args()
    if args.reproduce_original_only:
        print(json.dumps(original_replay(), indent=2))
        return
    cases = json.loads(RECORDS.read_text(encoding="utf-8"))["cases"]
    rows = []
    with TemporaryDirectory(prefix="context-masks-") as directory:
        for index, case in enumerate(cases):
            rows.extend(replay(case, args.seed + index, Path(directory)))
            print(case[0], flush=True)
    groups = defaultdict(list)
    for row in rows:
        key = row["method"], row["level"]
        groups[(*key, row["pattern"])].append(row)
        groups[(*key, "all")].append(row)
    summaries = [{"method": method, "level": level, "pattern": pattern, **summarize(group)}
                 for (method, level, pattern), group in sorted(groups.items())]
    args.output.write_text(json.dumps({"seed": args.seed, "python": sys.version.split()[0],
                                       "platform": platform.platform(), "summaries": summaries,
                                       "rows": rows}, indent=2) + "\n", encoding="utf-8")
    if any(row["error"] for row in rows):
        raise SystemExit("One or more assessments failed. See the results file.")


if __name__ == "__main__":
    main()
