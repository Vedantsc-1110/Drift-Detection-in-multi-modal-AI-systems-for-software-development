"""Evaluation invariants independent of the detector's accuracy."""

import csv
import json

from contextgraph.benchmark_drift import benchmark
from contextgraph.benchmark_extraction import semantic_benchmark
from contextgraph.evaluate_system import BENCHMARK, main
from contextgraph.evaluation_metrics import Timings, drift_metrics, ratio


def observation(expected, predicted, categories):
    return {"expected": {"categories": expected, "severity": "HIGH", "action": "RE-PLAN"},
            "prediction": {"assessment": predicted, "categories": categories, "severity": None, "action": "RE-BRIEF"},
            "traceability": []}


def test_alert_math_retains_abstention_and_requires_exact_categories():
    rows = [
        observation(["Code Drift"], "affected", ["Spec Drift"]),
        observation(["Code Drift"], "affected", ["Code Drift"]),
        observation(["Code Drift"], "indeterminate", []),
        observation([], "indeterminate", []),
        observation([], "unaffected", []),
        observation([], "affected", ["Code Drift"]),
    ]
    scores = drift_metrics(rows)
    assert scores["counts"] == {"tp": 2, "fp": 1, "fn": 0, "tn": 1, "abstained_positive": 1, "abstained_negative": 1}
    for metric in ("precision", "recall", "f1", "decision_coverage"):
        assert scores[metric]["value"] == 2/3
    for metric in ("false_positive_rate", "false_negative_rate", "classification_accuracy"):
        assert scores[metric]["value"] == 1/3
    assert ratio(0, 0)["value"] is None
    assert 0 < ratio(5, 5)["wilson95"][0] < 1


def test_replay_runs_same_claims_with_and_without_boosting():
    data = semantic_benchmark(BENCHMARK, Timings(), None, .8)
    replay = data["recorded_fixture"]
    assert replay["judgment_coverage"]["n"] == 4
    assert replay["probabilistic_extraction_precision"]["value"] == .5
    scores = replay["corroboration_ablation"]
    assert scores["adjusted_confidence"]["at_threshold"]["recall"]["value"] >         scores["original_confidence"]["at_threshold"]["recall"]["value"]
    for claim in replay["predictions"]:
        if not claim["correct"]:
            assert claim["original_confidence"] == claim["adjusted_confidence"]
    assert data["live_llm"]["status"] == "unavailable"


def test_scenario_split_and_identical_intervention_predictions():
    rows, metrics = benchmark(BENCHMARK / "drift_scenarios.json", BENCHMARK / "drift_gold.json",
                              "development", Timings(), 2, 7, 5)
    assert {row["case"] for row in rows} == {"dev-label"}
    assert {row["completeness"] for row in rows} == {"complete", "incomplete"}
    results = {(row["method"], row["completeness"], row["agent"]): row["prediction"] for row in rows}
    assert results["snapshot_only", "complete", "reporting"] ==         results["without_impact_traversal", "complete", "reporting"]
    assert "bootstrap95" not in metrics[0]["metrics"]["recall"]
    trace = next(row for row in rows if row["method"] == "full_pipeline" and row["completeness"] == "complete"
                 and row["agent"] == "booking")
    assert trace["traceability"] and all(trace["traceability"])


def test_cli_writes_all_formats_without_external_inputs(tmp_path, monkeypatch):
    monkeypatch.delenv("OFBIZ_ROOT", raising=False)
    out = tmp_path / "reports"
    assert main(["--split", "development", "--out", str(out), "--documents", str(tmp_path / "missing.yaml"),
                 "--repeats", "1", "--bootstrap", "5"]) == 0
    payload = json.loads((out / "results.json").read_text())
    assert payload["configuration"]["split"] == "development"
    assert payload["extraction"]["cuad"]["status"] == "unavailable"
    assert payload["extraction"]["enterprise_documents"]["status"] == "unavailable"
    assert payload["performance"]["incremental_equivalence"]["normalized_rdf_equal"]
    assert payload["performance"]["git_to_patch_runs"][0]["patches"] > 0
    assert all((out / name).stat().st_size > 0 for name in [
        "report.md", "metrics.csv", "predictions.csv", "ablation.csv", "extraction.csv", "latency.csv",
        "latency-summary.csv", "precision-recall.csv", "precision-recall.svg", "latency.svg"])
    with (out / "ablation.csv").open(newline="") as stream:
        assert any(row["method"] == "without_confidence_boosting" for row in csv.DictReader(stream))
    assert "<svg" in (out / "latency.svg").read_text()
