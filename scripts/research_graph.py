"""SPARQL, assertion quality and independent review scoring."""

import json
from pathlib import Path
import random
import runpy
from time import perf_counter

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, XSD

from contextgraph.assertions import CTX
from contextgraph.benchmark_extraction import digest, semantic_benchmark, validated
from contextgraph.bridges import discover_bridges, insert_bridges
from contextgraph.contract_store import ContractStore
from contextgraph.evaluation_metrics import ratio, unavailable


def predefined(root, scratch):
    fixture = runpy.run_path(str(root / "tests/test_part3_integration.py"))
    union = fixture["build_union"]()
    partitions = {}
    for row in union:
        kind = str(union.value(row[0], RDF.type)).rsplit("/", 1)[-1]
        name = fixture["GRAPH_OF_TYPE"].get(kind, "urn:ofbiz_structural")
        partitions.setdefault(name, Graph()).add(row)
    result = {}
    for legacy in (False, True):
        policy = "legacy_candidate_projection" if legacy else "strict_verified"
        store = ContractStore(scratch / policy)
        try:
            for name, graph in partitions.items():
                store.load_graph(graph, name)
            discovered = discover_bridges(union)
            insert_bridges(store, discovered, legacy_candidates=legacy)
            answers, grades = fixture["_score"](store)
            projected = store.graph("urn:bridges")
            expected = fixture["EXPECTED_BRIDGES"]
            checked = []
            for p, s, o in sorted(expected):
                matches = [(left, pred, right) for left, pred, right in projected.triples((None, CTX[p], None))
                           if fixture["_short"](str(left)) == s and fixture["_short"](str(right)) == o]
                checked.append({"predicate": p, "source": s, "target": o, "present": bool(matches)})
            def rows(graph):
                return {(s, p, Literal(str(o)) if isinstance(o, Literal) and o.datatype == XSD.string else o)
                        for s, p, o in graph}

            checks = {name: bool(graph) and rows(store.graph(name)) == rows(graph)
                      for name, graph in partitions.items()}
            checks["default_empty"] = not store.sparql("ASK WHERE { ?s ?p ?o }")[0]["boolean"]
            report = validated({**partitions, "urn:bridges": projected})
            result[policy] = {"query_accuracy": ratio(sum(hit for _, hit in grades), len(grades)),
                              "queries": [{"key": key, "correct": correct, "actual": answers[key],
                                           "expected": fixture["EXPECTED_QUERIES"][key]} for key, correct in grades],
                              "fixture_edge_recall": ratio(sum(row["present"] for row in checked), len(checked)),
                              "fixture_edges": checked, "named_graph_isolation": checks, "validation": report}
        finally:
            store.close()
    return {"origin": "synthetic-integration-test-fixture", "metrics": result,
            "independent_enterprise_bridge_review": unavailable("No independent review of 20 real edges supplied.")}


def reviewed_bridges(ttl, review):
    if ttl is None or review is None:
        return unavailable("Supply verified bridge Turtle and independently reviewed held-out labels.")
    labels = json.loads(review.read_text(encoding="utf-8"))
    if (not labels.get("reviewer") or labels.get("split") != "held-out"
            or labels.get("graph_sha256") != digest(ttl)):
        raise ValueError("Bridge review must record reviewer, held-out split and exact graph SHA-256")
    expected = {}
    for row in labels["judgments"]:
        key = tuple(row["triple"])
        if (len(key) != 3 or key in expected or type(row["correct"]) is not bool
                or not all(isinstance(term, str) and ":" in term for term in key)):
            raise ValueError("Bridge review requires unique absolute IRI triples and boolean judgments")
        expected[key] = row["correct"]
    if len(expected) < 20:
        raise ValueError("Bridge review requires at least 20 distinct judgments")
    graph = Graph().parse(ttl, format="turtle")
    rows = [{"triple": key, "expected": answer, "asserted": tuple(map(URIRef, key)) in graph}
            for key, answer in expected.items()]
    hits = sum(row["expected"] == row["asserted"] for row in rows)
    tp = sum(row["expected"] and row["asserted"] for row in rows)
    return {"origin": "independent-submitted-review", "rows": rows, "accuracy": ratio(hits, len(rows)),
            "precision": ratio(tp, sum(row["asserted"] for row in rows)),
            "recall": ratio(tp, sum(row["expected"] for row in rows))}


def replay_ablation(directory, timings):
    start = perf_counter()
    evidence = Graph().parse(directory / "semantic_evidence.ttl")
    from contextgraph.benchmark_extraction import read_json
    gold = {tuple(row[:3]): row[3] for row in read_json(directory / "semantic_gold.json")["items"]}
    predicates = {CTX.dependsOn}
    direct = {tuple(str(term).removeprefix(str(CTX)) for term in triple)
              for predicate in predicates for triple in evidence.triples((None, predicate, None))}
    deterministic_ms = (perf_counter() - start) * 1000
    base = semantic_benchmark(directory, timings, None, 0.8)["recorded_fixture"]
    payload = base["predictions"]
    raw = {tuple(row["triple"]) for row in payload}
    supported = {tuple(row["triple"]) for row in payload if row["corroboration"] == "direct"}
    results = {}
    for name, predictions, cost in (
        ("deterministic", direct, deterministic_ms),
        ("probabilistic_replay", raw, base["local_ms"]),
        ("hybrid_without_corroboration", direct | raw, deterministic_ms + base["local_ms"]),
        ("complete_hybrid", direct | supported, deterministic_ms + base["local_ms"]),
    ):
        judged = predictions & gold.keys()
        hits = sum(gold[key] for key in judged)
        results[name] = {"correctness": ratio(hits, len(judged)), "coverage": ratio(hits, sum(gold.values())),
                         "unsupported": len(predictions - (direct | supported)), "unjudged": len(predictions - judged),
                         "local_ms": cost, "cost_note": "Replay modes share the measured full replay cost."}
    return {"origin": "mocked-provider-synthetic-input", "results": results, "model": base["model"]}


def reviewed_claims(predictions, reviews, seed, sample_out):
    """Sample unique exported model claims before revealing independent judgments."""
    if predictions is None:
        return unavailable("No independently reviewed open-ended business claim pool supplied.")
    claims = json.loads(predictions.read_text(encoding="utf-8"))["claims"]
    by_id = {(row["subject"], row["predicate"], row["object"], row["source_sha256"]): row for row in claims}
    if len(by_id) < 50:
        return unavailable(f"Need 50 distinct source-grounded claims. Received {len(by_id)}.")
    picked = random.Random(seed).sample(sorted(by_id), 50)
    sample_out.write_text(json.dumps({"seed": seed, "claims": [
        {"id": index, **{key: by_id[claim].get(key) for key in
                        ("subject", "predicate", "object", "source_sha256", "source", "evidence")}}
        for index, claim in enumerate(picked, 1)]}, indent=2), encoding="utf-8")
    if reviews is None:
        return unavailable("A blinded 50-claim sample was exported for independent human review.")
    labels = json.loads(reviews.read_text(encoding="utf-8"))
    if (not labels.get("reviewer") or labels.get("sample_sha256") != digest(sample_out)
            or labels.get("split") != "held-out"):
        raise ValueError("Review must record reviewer, held-out split and exact sampled SHA-256")
    outcomes = {row["id"]: row for row in labels["judgments"]}
    if len(labels["judgments"]) != 50 or set(outcomes) != set(range(1, 51)):
        raise ValueError("Review must supply one decision for all 50 sampled claims")
    if any(type(row.get(key)) is not bool for row in outcomes.values()
           for key in ("correct", "source_supported", "corroborated")):
        raise ValueError("Every judgment requires three boolean decisions")
    pairs = [(by_id[claim]["confidence"], outcomes[index]) for index, claim in enumerate(picked, 1)]
    if any(type(confidence) not in (float, int) or not 0 <= confidence <= 1 for confidence, _ in pairs):
        raise ValueError("Invalid confidence in claim export")
    bins = [{"lo": bucket / 5, "n": len(group),
             "mean_confidence": sum(score for score, _ in group) / len(group),
             "empirical_accuracy": sum(row["correct"] for _, row in group) / len(group)}
            for bucket in range(5)
            if (group := [(score, row) for score, row in pairs if min(int(score * 5), 4) == bucket])]
    return {"origin": "independently-reviewed-submitted-claims", "review_sha256": digest(reviews),
            "semantic_accuracy": ratio(sum(row["correct"] for _, row in pairs), 50),
            "corroboration": ratio(sum(row["corroborated"] for _, row in pairs), 50),
            "unsupported_claims": ratio(sum(not row["source_supported"] for _, row in pairs), 50),
            "brier": sum((score - row["correct"]) ** 2 for score, row in pairs) / 50,
            "confidence_bins": bins}
