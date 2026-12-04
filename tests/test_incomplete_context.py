from rdflib import Graph, Literal
from rdflib.namespace import RDF

from contextgraph.assertions import CTX, evidence, observe
from contextgraph.contract_store import ContractStore
from contextgraph.drift.drift_pipeline import run_agents
from contextgraph.drift.orchestration import _decision
from contextgraph.drift.registry import ContextRegistry
from contextgraph.drift.severity import evidence_bounds, explain


def exercise(tmp_path, before, after, observed, *, assumptions=()):
    store = ContractStore(tmp_path / "store")
    try:
        registry = ContextRegistry(store)
        project = registry.register_project("test", "Typed scope")
        registry.publish_ground_truth(before, "pinned")
        pinned = set(registry.graph("urn:truth-version:pinned"))
        registry.register_agent("operator", "Operator", "test", project=project,
                                task=CTX.ingestionTask, assumptions=assumptions)
        checkpoint = registry.checkpoint("operator", graph=observed, context_version="pinned", complete=False)
        unrelated = Graph()
        for row in before:
            unrelated.add(row)
        unrelated.set((CTX.myService, CTX.signature, Literal("intermediate()")))
        registry.publish_ground_truth(unrelated, "intermediate")
        registry.publish_ground_truth(after, "latest")
        original = run_agents(registry, recover_context=False, log=False)["agents"]["operator"]
        improved = run_agents(registry, log=False)["agents"]["operator"]
        assert set(registry.graph(checkpoint["graph"])) == set(observed)
        assert set(registry.graph("urn:truth-version:pinned")) == pinned
        return original, improved
    finally:
        store.close()


def rdf(*rows):
    graph = Graph()
    for row in rows:
        graph.add(row)
    return graph


def test_recovers_multivalued_breakage_through_a_missing_edge_and_cycle(tmp_path):
    task = (CTX.ingestionTask, RDF.type, CTX.Task)
    shared = (task, (CTX.ingestionTask, CTX.dependsOn, CTX.worker),
              (CTX.worker, CTX.calls, CTX.myService), (CTX.myService, CTX.dependsOn, CTX.worker),
              (CTX.myService, RDF.type, CTX.Service), (CTX.myService, CTX.signature, Literal("unchanged()")))
    removed = (CTX.myService, CTX.signature, Literal("executeOld()"))
    before = rdf(*shared, removed)
    witness = observe(before, removed, evidence(CTX.Parser, "file:///service.xml",
                      "2026-01-01T00:00:00Z", 1.0, "deterministic", "line 9"))
    after = rdf(*shared, (CTX.myService, CTX.signature, Literal("executeNew()")))
    original, improved = exercise(tmp_path, before, after, rdf(task))
    assert original["api_breakage_evidence"] == []
    assert improved["remediation"] == "RE-BRIEF"
    assert improved["severity"]["inputs"]["breakage"] == "signature"
    assert improved["severity_bounds"]["lower"] <= improved["severity"]["score"] <= improved["severity_bounds"]["upper"]
    assert len(improved["changes"]["modifications"]) == 1
    assert improved["changes"]["modifications"][0]["old"]["object"]["value"] == "executeOld()"
    finding = next(item for item in improved["findings"] if item.get("recovered_from_version"))
    assert finding["evidence"][0]["record"] == str(witness)
    assert finding["evidence"][0]["graph"] == "urn:truth-version:pinned"
    deps = improved["assessment_evidence"]["dependencies"]
    assert {item["resource"] for item in deps["inferred"]} == {str(CTX.worker), str(CTX.myService)}


def test_unwitnessed_or_low_support_bridge_defers(tmp_path):
    task = (CTX.ingestionTask, RDF.type, CTX.Task)
    row = (CTX.policy, CTX.constrains, CTX.ingestionTask)
    kind = (CTX.policy, RDF.type, CTX.Policy)
    before = rdf(task, row, kind, (CTX.policy, CTX.requirementText, Literal("before")))
    after = rdf(task, row, kind, (CTX.policy, CTX.requirementText, Literal("after")))
    for graph in (before, after):
        observe(graph, row, evidence(CTX.Model, "urn:policy:document", "2026-01-01T00:00:00Z",
                                     .45, "probabilistic", "page 2", supportType="INDIRECT"))
    original, improved = exercise(tmp_path, before, after, rdf(task, row))
    assert original["assessment"] == "affected"
    assert improved["assessment"] == "indeterminate"
    assert improved["patch"] is None
    assert improved["uncertain_facts"]
    assert improved["severity_bounds"]["upper"] == 1.0
    assert _decision(improved)["recommended_action"] is None


def test_witnessed_reverse_constraint_participates_in_spec_drift(tmp_path):
    task = (CTX.ingestionTask, RDF.type, CTX.Task)
    row = (CTX.policy, CTX.constrains, CTX.ingestionTask)
    kind = (CTX.policy, RDF.type, CTX.Policy)
    before = rdf(task, row, kind, (CTX.policy, CTX.requirementText, Literal("before")))
    after = rdf(task, row, kind, (CTX.policy, CTX.requirementText, Literal("after")))
    for graph in (before, after):
        observe(graph, row, evidence(CTX.Parser, "urn:policy:document", "2026-01-01T00:00:00Z",
                                     1.0, "deterministic", "page 2"))
    _, improved = exercise(tmp_path, before, after, rdf(task))
    assert improved["categories"] == ["Spec Drift"]
    assert improved["remediation"] == "RE-PLAN"
    finding = improved["findings"][0]
    assert finding["impact"]["path"][-1]["direction"] == "reverse"


def test_wrong_direction_and_ambiguous_assumption_do_not_create_impact(tmp_path):
    task = (CTX.ingestionTask, RDF.type, CTX.Task)
    shared = (task, (CTX.myService, RDF.type, CTX.Service),
              (CTX.myService, CTX.calls, CTX.ingestionTask),
              (CTX.guess, RDF.type, CTX.Assumption),
              (CTX.guess, CTX.about, CTX.myService), (CTX.guess, CTX.about, CTX.second),
              (CTX.guess, CTX.assumptionKey, Literal("runtime")))
    before = rdf(*shared, (CTX.myService, CTX.signature, Literal("before")))
    after = rdf(*shared, (CTX.myService, CTX.signature, Literal("after")))
    _, improved = exercise(tmp_path, before, after, rdf(task), assumptions=[CTX.guess])
    assert not improved["findings"]
    assert improved["decision_status"] == "deferred"
    assert improved["assessment_evidence"]["dependencies"]["unresolved_assumptions"] == [str(CTX.guess)]


def test_partial_severity_bounds_do_not_treat_heuristics_as_verified_factors():
    inputs = {"criticality": "high", "breakage": "additive", "directness": 2,
              "assumption": False, "constraint": True, "conflicting": False}
    origins = {key: "heuristic" for key in inputs}
    origins["criticality"] = "caller-supplied"
    severity = explain(inputs, origins, "MEDIUM", [{"category": "Spec Drift", "impact": {}}])
    bounds = evidence_bounds("affected", severity)
    assert bounds["lower"] == 0.22
    assert bounds["upper"] == 0.97
    assert {"breakage", "constraint"} <= set(bounds["unknown_factors"])
    assert "criticality" not in bounds["unknown_factors"]
