import csv
import json
from pathlib import Path
import sys

import pytest
import sqlite3
from rdflib import BNode, Graph, Literal, URIRef

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

from evaluate_final_research import load_live, timing_summary, write_outputs
from research_drift import canonical_graph_hash, holdout, remediation_trial
from research_extraction import compare_sets, extraction_inventory
from research_graph import replay_ablation, reviewed_bridges, reviewed_claims
from contextgraph import benchmark_extraction
from contextgraph.assertions import CTX
from contextgraph.benchmark_extraction import digest
from contextgraph.drift import event_log
from contextgraph.evaluation_metrics import Timings


def test_coverage_uses_exact_declaration_identity():
    gold = {("accounting", "method", "A.java", "post", 13), ("order", "service", "orders.xml", "find")}
    predicted = {("accounting", "method", "A.java", "post", 14), ("order", "service", "orders.xml", "find")}
    score = compare_sets(gold, predicted)
    assert (score["tp"], score["fp"], score["fn"]) == (1, 1, 1)
    assert score["coverage"]["value"] == score["precision"]["value"] == .5


def test_named_graph_inventory_matches_production_file_uri(tmp_path):
    artifact = tmp_path / "native.ttl"
    artifact.write_text('''
        @prefix ctx: <http://context.example.org/> .
        @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
        ctx:service a ctx:Service ; rdfs:label "sample" ;
            ctx:definedIn <file:///applications/order/servicedef/services.xml> .
        ctx:method a ctx:JavaMethod ; rdfs:label "get" ; ctx:atLine 13 ;
            ctx:definedIn <file:///applications/order/A.java> .
    ''')
    gold = {("order", "service", "applications/order/servicedef/services.xml", "sample"),
            ("order", "method", "applications/order/A.java", "get", 13)}
    scored = extraction_inventory(tmp_path, artifact, tmp_path, gold)
    assert scored["aggregate"]["tp"] == 2
    assert scored["aggregate"]["coverage"]["value"] == 1


def test_canonical_graph_hash_survives_blank_nodes_and_timestamps():
    prop = URIRef("urn:research:value")
    time = URIRef("http://www.w3.org/ns/prov#atTime")
    a, b = Graph(), Graph()
    for graph, subject, stamp in ((a, BNode("a"), "morning"), (b, BNode("b"), "evening")):
        graph.add((subject, prop, Literal(7)))
        graph.add((subject, time, Literal(stamp)))
    assert canonical_graph_hash(a) == canonical_graph_hash(b)
    b.add((URIRef("urn:another"), prop, Literal(4)))
    assert canonical_graph_hash(a) != canonical_graph_hash(b)


def test_review_requires_a_blinded_sample_and_complete_labels(tmp_path):
    pool, sample, reviews = (tmp_path / name for name in ("pool.json", "sample.json", "reviews.json"))
    pool.write_text(json.dumps({"claims": [
        {"subject": f"subject-{index}", "predicate": "dependsOn", "object": "service",
         "source_sha256": "test-digest", "confidence": .7} for index in range(55)]}))
    assert reviewed_claims(pool, None, 55, sample)["status"] == "unavailable"
    rows = json.loads(sample.read_text())["claims"]
    assert len({row["subject"] for row in rows}) == 50
    assert all("confidence" not in row for row in rows)
    label = {"sample_sha256": digest(sample), "split": "held-out", "reviewer": "fixture reviewer",
             "judgments": [{"id": index, "correct": index > 5, "source_supported": True, "corroborated": False}
                           for index in range(1, 51)]}
    reviews.write_text(json.dumps(label))
    result = reviewed_claims(pool, reviews, 55, sample)
    assert result["semantic_accuracy"]["value"] == .9
    assert result["unsupported_claims"]["value"] == 0
    label["judgments"].pop()
    reviews.write_text(json.dumps(label))
    with pytest.raises(ValueError, match="all 50"):
        reviewed_claims(pool, reviews, 55, sample)


def test_latency_excludes_unsuccessful_calls_and_keeps_maximum():
    timings = [{"stage": "local", "workload": "500", "status": status, "milliseconds": ms}
               for status, ms in (("measured", 1), ("measured", 9), ("error", 200))]
    assert timing_summary(timings) == [{"stage": "local", "workload": "500", "n": 2,
                                        "median_ms": 5, "p95_ms": 9, "maximum_ms": 9}]


def test_exports_keep_abstentions_and_unavailable_precision(tmp_path):
    record = {"method": "improved", "level": 75, "pattern": "critical",
              "precision": {"value": None, "status": "unavailable", "n": 0},
              "counts": {"tp": 0, "fp": 0, "fn": 0, "tn": 0,
                         "abstained_positive": 1, "abstained_negative": 2}}
    write_outputs(tmp_path, {"experiments": {"incomplete_context": {"summaries": [record]}},
                             "timings": [], "timing_summary": []})
    with (tmp_path / "confusion_matrices.csv").open(newline="") as stream:
        decisions = list(csv.DictReader(stream))
    assert decisions[0]["abstained_positive"] == "1"
    assert decisions[0]["abstained_negative"] == "2"
    with (tmp_path / "precision_recall_f1.csv").open(newline="") as stream:
        metrics = list(csv.DictReader(stream))
    assert metrics[0]["metric"] == "incomplete_context.improved.75pct.critical.precision"
    assert metrics[0]["status"] == "unavailable"
    assert metrics[0]["value"] == ""


@pytest.mark.skipif(not (REPO / "evaluation/system").is_dir(), reason="Research benchmark is packaged on main")
def test_replay_reports_mocks_and_comparable_methods():
    report = replay_ablation(REPO / "evaluation/system", Timings())
    assert report["origin"] == "mocked-provider-synthetic-input"
    original = report["results"]["hybrid_without_corroboration"]
    verified = report["results"]["complete_hybrid"]
    assert verified["unsupported"] <= original["unsupported"]
    assert set(report["results"]) == {"deterministic", "probabilistic_replay",
                                       "hybrid_without_corroboration", "complete_hybrid"}


def test_toy_recovery_marks_stale_outputs_and_deferrals():
    missed = remediation_trial("RE-PLAN", {"assessment": "unaffected", "action": "CONTINUE"}, "event", "agent")
    restart = remediation_trial("RE-PLAN", {"assessment": "affected", "action": "RESTART"}, "event", "agent")
    deferred = remediation_trial("RE-PLAN", {"assessment": "indeterminate", "action": "RE-BRIEF"}, "event", "agent")
    assert not missed["output_correct"] and missed["completed"]
    assert restart["output_correct"] and restart["wasted_recompute_units"] == 2
    assert not deferred["completed"]


@pytest.mark.skipif(not (REPO / "evaluation/system").is_dir(), reason="Research benchmark is packaged on main")
def test_holdout_excludes_tuning_and_keeps_scope_complete():
    cases = holdout(REPO / "evaluation/system")
    ids = {case["id"] for case, _ in cases}
    assert "dev-label" not in ids
    assert {"service-deletion", "optional-parameter", "comment-only", "workflow-dependency"} <= ids
    assert all(set(gold) == {"booking", "reporting", "dispatch"} for _, gold in cases)


def test_bridge_review_validates_exact_heldout_graph(tmp_path):
    ttl, review = (tmp_path / name for name in ("bridges.ttl", "bridge-review.json"))
    ttl.write_text("<urn:a:0> <urn:relation> <urn:b> .")
    data = {"reviewer": "independent fixture", "split": "held-out", "graph_sha256": digest(ttl),
            "judgments": [{"triple": [f"urn:a:{i}", "urn:relation", "urn:b"], "correct": i == 0}
                          for i in range(20)]}
    review.write_text(json.dumps(data))
    assert reviewed_bridges(ttl, review)["accuracy"]["value"] == 1
    data["judgments"].pop()
    review.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="at least 20"):
        reviewed_bridges(ttl, review)


def test_event_log_releases_connections_for_ephemeral_runs(tmp_path, monkeypatch):
    connect = sqlite3.connect
    opened = []
    def track(*args, **kwargs):
        connection = connect(*args, **kwargs)
        opened.append(connection)
        return connection
    monkeypatch.setattr(event_log.sqlite3, "connect", track)
    log = event_log.ContextEventLog(tmp_path / "benchmark.sqlite")
    assert log.log("benchmark", {"scenario": "scope"}) == 1
    assert log.rows()[0]["detail"] == {"scenario": "scope"}
    assert len(opened) == 3
    for connection in opened:
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            connection.execute("SELECT 1")


def test_cuad_shacl_scope_reports_sample_without_limiting_projection(tmp_path, monkeypatch):
    titles = ("Contract Alpha", "Contract Beta")
    corpus = tmp_path / "fixture.json"
    corpus.write_text(json.dumps({"data": [
        {"title": title, "paragraphs": [{"context": title, "qas": []}]} for title in titles]}))
    observed_validation_sizes = []

    def extracted(title, **_options):
        subject = URIRef("urn:source:" + title.split()[-1])
        data = Graph()
        data.add((subject, CTX.sourceIdentifier, Literal(title)))
        data.add((subject, CTX.sourceText, Literal(title)))
        return {"graph": data}

    def validate(partitions):
        observed_validation_sizes.append(len(set(partitions["urn:cuad"].subjects(CTX.sourceIdentifier))))
        return {"shacl_conforms": True}

    monkeypatch.setattr(benchmark_extraction.cuad_source, "verify", lambda path: None)
    monkeypatch.setattr(benchmark_extraction.cuad_source, "load_original", lambda path: titles)
    monkeypatch.setattr(benchmark_extraction.cuad, "extract_contract", extracted)
    monkeypatch.setattr(benchmark_extraction, "validated", validate)
    result = benchmark_extraction.cuad_benchmark(corpus, 2, 14, Timings(), 1, shacl_count=1)
    assert result["document_text_accuracy"]["hits"] == 2
    assert result["validation"]["shacl_documents"] == 1
    assert result["validation"]["full_partition_shacl"] == "not run"
    assert observed_validation_sizes == [1]
