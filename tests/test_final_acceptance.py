import json

from fastapi.testclient import TestClient
import pytest
from rdflib import Graph, Literal
from rdflib.namespace import RDF, RDFS

from contextgraph.assertions import CTX, evidence, observe
from contextgraph.contract_api import create_app
from contextgraph.contract_store import ContractStore
from contextgraph.drift.registry import ContextRegistry
from contextgraph.pipeline import run as legacy_extract
from contextgraph.prob.client import Completion
from contextgraph.query_budget import QueryBudget, validate_query
from scripts.demo_drift_orchestration import resume_live_demo, run_demo


@pytest.fixture
def runtime(tmp_path):
    store = ContractStore(tmp_path / "quads")
    try:
        yield store, ContextRegistry(store)
    finally:
        store.close()


def test_current_version_queries_and_explicit_history(runtime):
    store, registry = runtime
    graph = Graph().parse(data="""
        @prefix ctx: <http://context.example.org/> .
        @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
        ctx:invoice a ctx:Service ; rdfs:label "createInvoice" ; ctx:hasInputParam ctx:condition .
        ctx:condition rdfs:label "invoiceTypeId" .
        ctx:policy a ctx:Policy ; rdfs:label "Current approval policy" ; ctx:constrains ctx:invoice .
        ctx:agreement a ctx:Contract ; rdfs:label "Operations agreement" ; ctx:hasClause ctx:clause .
        ctx:clause ctx:mentionsEntity ctx:book .
        ctx:book a ctx:Entity ; rdfs:label "Ledger" ;
          ctx:definedIn <file:///applications/datamodel/entitydef/accounting-entitymodel.xml> .
    """, format="turtle")
    claim = (CTX.policy, RDFS.label, Literal("Current approval policy"))
    record = observe(graph, claim, evidence(CTX.Model, "urn:public:policy", "2026-01-01T00:00:00Z",
                    .5, "probabilistic", "page 1", supportType="DIRECT", modelId="evaluation-model"))
    store.load_graph(graph, "urn:document_semantic")
    registry.publish_ground_truth(graph, "initial")
    historical = set(registry.graph("urn:truth-version:initial"))
    graph.remove((record, None, None))
    graph.set((CTX.policy, RDFS.label, Literal("Revised approval policy")))
    registry.publish_ground_truth(graph, "revised")
    assert set(registry.graph("urn:truth-version:initial")) == historical
    with TestClient(create_app(store, context_registry=registry)) as api:
        assert api.get("/services/createInvoice/io").json()["rows"] == [{"param": "invoiceTypeId"}]
        assert api.get("/policies/for-service").json()["rows"] == [{"policy": "Revised approval policy"}]
        assert api.get("/contracts/for-module?module=accounting").json()["rows"] == [{"contract": "Operations agreement"}]
        assert api.get("/contracts/for-entity?entity=Ledger").json()["rows"][0]["contract"] == str(CTX.agreement)
        assert api.get("/facts/low-confidence").json()["rows"] == []
        assert api.get("/node", params={"uri": str(CTX.policy)}).json()["label"] == "Revised approval policy"
        assert api.get("/assertions", params={"subject": str(CTX.policy)}).json()["assertions"] == []
        witnesses = api.get("/assertions", params={"subject": str(CTX.policy),
                            "graph": "urn:truth-version:initial"}).json()["assertions"]
        assert [(row["modelId"], row["supportType"]) for row in witnesses] == [("evaluation-model", "DIRECT")]
        assert api.get("/contracts/for-module", params={"module": "../accounting"}).status_code == 400


def test_empty_registry_dashboard_reports_state(runtime):
    store, registry = runtime
    with TestClient(create_app(store, context_registry=registry)) as api:
        assert "No version published" in api.get("/context/dashboard").text
        assert api.get("/context/version").json() == {"current": None}
        assert api.get("/graph/statistics").json()["entities"] == 0


def test_cross_origin_context_mutation_is_rejected(runtime):
    store, registry = runtime
    registry.publish_ground_truth(Graph(), "initial")
    assert len(registry.graph("urn:ground_truth")) == len(registry.graph("urn:truth-version:initial")) == 0
    with TestClient(create_app(store, context_registry=registry)) as api:
        original = registry.events.read(limit=1)[0]["id"]
        assert api.post("/context/assess", headers={"Origin": "https://foreign.example"}, json={}).status_code == 403
        assert registry.events.read(limit=1)[0]["id"] == original
        assert api.post("/context/assess", headers={"Origin": "http://testserver"}, json={}).status_code == 200


def test_bulk_load_retains_partition_isolation(tmp_path):
    source = tmp_path / "two.ttl"
    source.write_text("<urn:first> a <urn:type> . <urn:second> a <urn:type> .", encoding="utf-8")
    store = ContractStore(tmp_path / "bulk")
    try:
        assert store.load_initial_file(source, "urn:ofbiz_structural") == 2
        assert store.sparql("ASK WHERE { ?s ?p ?o }") == [{"boolean": False}]
        with pytest.raises(ValueError, match="new named graph"):
            store.load_initial_file(source, "urn:ofbiz_structural")
    finally:
        store.close()


@pytest.mark.parametrize("component", ["order", "../accounting"])
def test_legacy_extractor_rejects_invalid_source_before_publication(tmp_path, component):
    output = tmp_path / "out"
    with pytest.raises(ValueError, match="OFBiz"):
        legacy_extract(tmp_path, component, output)
    assert not output.exists()


def test_dataset_free_query_avoids_snapshot_without_weakening_isolation(monkeypatch):
    class OfflineStore:
        @property
        def _store(self):
            pytest.fail("A query with no graph patterns must not open the persistent store")

    budget = QueryBudget(OfflineStore())
    monkeypatch.setattr(budget, "_worker", lambda source, *_: source)
    assert budget._execute("SELECT ?n WHERE { VALUES ?n { 1 } }", 2, 10) == "--empty"
    assert validate_query("SELECT ?g WHERE { GRAPH ?g {} }")
    assert validate_query("ASK { FILTER EXISTS { ?s ?p ?o } }")
    assert validate_query("DESCRIBE <urn:resource>")
    with pytest.raises(ValueError, match="SERVICE"):
        validate_query("ASK { FILTER EXISTS { SERVICE <https://example.invalid/> { ?s ?p ?o } } }")


class FixtureModel:
    name = "fixture:acceptance"

    def complete(self, system, user):
        request = json.loads(user)
        if "artifact" not in system:
            return Completion(json.dumps({"plan": f"Verify the {request['return_type']} output."}),
                              "fixture", "acceptance")
        source = request["inputs"]["source"]
        declared = source.split("static ", 1)[1].split(" ", 1)[0]
        return Completion(json.dumps({"plan": f"Check {declared}.", "artifact": f"Returns {declared}."}),
                          "fixture", "acceptance")


def test_agent_drift_demo_publishes_execution_and_acknowledgment(tmp_path):
    root = tmp_path / "demo"
    report = run_demo(root, model=FixtureModel())
    execution = report["agent_execution"]
    assert execution["status"] == "succeeded"
    assert execution["version"] == report["manifest"]
    assert report["agents"]["A"]["assessment"] == "unaffected"
    assert "PaymentResult" in (root / "agent-work/before.md").read_text()
    assert execution["expected_return_type"] in (root / "agent-work/after.md").read_text()
    store = ContractStore(root / "quads")
    try:
        registry = ContextRegistry(store)
        assessment = registry.events.read(kind="assessment", limit=1)[0]
        with TestClient(create_app(store, context_registry=registry)) as api:
            detail = api.get(f"/context/drift/{assessment['id']}/agents/B/remediation").json()
            assert detail["execution"]["state"] == "succeeded"
            assert detail["status"]["agent_acknowledgement"]["checkpoint"]["graph"] == execution["checkpoint"]
            assert "B" not in api.get("/context/overview").json()["active_agents"]
    finally:
        store.close()


def test_live_demo_can_resume_after_failed_replan(tmp_path):
    class UnavailableDuringReplan(FixtureModel):
        def complete(self, system, user):
            if "artifact" not in system:
                raise RuntimeError("provider unavailable")
            return super().complete(system, user)

    root = tmp_path / "interrupted"
    with pytest.raises(RuntimeError, match="provider unavailable"):
        run_demo(root, model=UnavailableDuringReplan())
    failed = json.loads((root / "report.json").read_text(encoding="utf-8"))
    assert failed["agent_execution"]["status"] == "failed"
    recovered = resume_live_demo(root, FixtureModel())
    assert recovered["manifest"] == failed["manifest"]
    assert recovered["agent_execution"]["status"] == "succeeded"
    assert recovered["agent_execution"]["patch_id"] == failed["agents"]["B"]["patch"]["patch_id"]


def test_public_router_surface_against_disposable_run(tmp_path):
    from fastapi.routing import APIRoute
    from contextgraph.drift.orchestration import Orchestrator

    root = tmp_path / "routes"
    report = run_demo(root)
    store = ContractStore(root / "quads")
    try:
        registry = ContextRegistry(store)
        registry.register_specification(
            "audit", project=CTX["Project/finpay"], source_document="file:///audit.docx",
            version_id="audit-spec", requirements=[
                {"id": "retention", "category": "ubiquitous", "text": "The system shall retain event records."}])
        event = registry.events.read(kind="assessment", limit=1)[0]["id"]
        checkpoint = registry.agent("B")["checkpoint"]["graph"].rsplit("_", 1)[1]
        agent = f"/context/drift/{event}/agents/B"
        app = create_app(store, context_registry=registry,
                         orchestrator=Orchestrator(registry, root / "source", root / "state", seed_path="context.ttl"))
        urls = {
            "/assets/{name}": "/assets/monitoring.js", "/vendor/{name}": "/vendor/vis-network.min.js",
            "/context/agents/{agent_id}": "/context/agents/B",
            "/context/agents/{agent_id}/snapshots": "/context/agents/B/snapshots",
            "/context/agents/{agent_id}/snapshots/{checkpoint}": f"/context/agents/B/snapshots/{checkpoint}?limit=1",
            "/context/specifications/{spec_id}": "/context/specifications/audit",
            "/context/drift/{event_id}": f"/context/drift/{event}",
            "/context/drift/{event_id}/affected-agents": f"/context/drift/{event}/affected-agents",
            "/context/drift/{event_id}/agents/{agent_id}/severity": agent + "/severity",
            "/context/drift/{event_id}/agents/{agent_id}/patch": agent + "/patch",
            "/context/drift/{event_id}/agents/{agent_id}/remediation": agent + "/remediation",
            "/context/events/{event_id}": f"/context/events/{event}",
            "/context/compare": f"/context/compare?previous={report['baseline']}&latest={report['manifest']}",
            "/node": "/node?uri=" + str(CTX["Service/processPayment"]),
            "/assertions": "/assertions?subject=" + str(CTX["Service/processPayment"]),
            "/workbench/source": "/workbench/source?source=file:///Payment.java",
            "/workbench/neighborhood": "/workbench/neighborhood?uri=" + str(CTX["Service/processPayment"]),
            "/workbench/document": "/workbench/document?source=file:///Payment.java",
            "/services/dependencies": "/services/dependencies?service=processPayment",
            "/documents/for-service": "/documents/for-service?service=processPayment",
            "/contracts/for-entity": "/contracts/for-entity?entity=Ledger",
        }
        calls = {"/sparql": {"query": "ASK WHERE { GRAPH <urn:ground_truth> {?s ?p ?o} }"},
                 "/context/assess": {}, "/context/orchestrate": None}
        with TestClient(app) as api:
            for route in (route for route in app.routes if isinstance(route, APIRoute)):
                url = urls.get(route.path, route.path)
                if "POST" in route.methods:
                    response = api.post(url, json=calls[route.path])
                elif route.path == "/context/stream":
                    response = api.get(url, headers={"Last-Event-ID": "invalid"})
                    assert response.status_code == 400
                    continue
                else:
                    response = api.get(url, follow_redirects=False)
                expected = {"/": 307, "/workbench/document": 404}.get(route.path, 200)
                assert response.status_code == expected, (url, response.text)
    finally:
        store.close()
