"""HTTP contract regressions for persisted monitoring and SPARQL."""

import shutil
import subprocess
from pathlib import Path

import pytest
import httpx
from fastapi.testclient import TestClient
from git import Actor, Repo

from contextgraph.assertions import CTX
from contextgraph.contract_api import create_app
from contextgraph.contract_store import ContractStore
from contextgraph.drift.orchestration import Orchestrator
from contextgraph.drift.registry import ContextRegistry
from scripts.demo_drift_orchestration import JAVA, run_demo
from tests.test_command_center import _start_server


@pytest.fixture
def runtime(tmp_path):
    folder = tmp_path / "demo"
    demo = run_demo(folder)
    store = ContractStore(folder / "quads")
    try:
        yield store, ContextRegistry(store), demo, folder
    finally:
        store.close()


def test_monitoring_reads_real_orchestration_records(runtime):
    store, registry, demo, _ = runtime
    with TestClient(create_app(store, context_registry=registry)) as api:
        overview = api.get("/context/overview").json()
        assert overview["version"]["version"] == demo["manifest"]
        assert overview["statistics"]["entities"] > 0 and overview["statistics"]["relationships"] > 0
        assert overview["agent_count"] == 3
        assert overview["active_agents"] == ["B", "C"]
        assert overview["latest_extraction"]["event"] == "version_published"
        versions = api.get("/context/versions").json()["versions"]
        assert {row["version"] for row in versions} == {demo["manifest"], demo["baseline"]}
        comparison = api.get("/context/compare", params={"previous": demo["baseline"], "latest": demo["manifest"]}).json()
        assert comparison["counts"]["modifications"] > 0
        assert "TransactionResult" in str(comparison["modifications"])
        assert api.get("/context/compare", params={"previous": "missing", "latest": demo["manifest"]}).status_code == 404

        detail = api.get("/context/agents/B").json()
        assert detail["agent"]["checkpoint"]["version"] == demo["baseline"]
        graph = detail["agent"]["checkpoint"]["graph"]
        snapshot = api.get(f"/context/agents/B/snapshots/{graph.rsplit('_', 1)[-1]}?limit=2").json()
        assert len(snapshot["facts"]) == 2 and snapshot["total_triples"] > 2
        event = detail["history"][0]["id"]
        assert api.get(f"/context/drift/{event}/affected-agents").json()["agents"] == [
            item for item in detail["history"][0]["agents"] if item["assessment"] == "affected"
        ] + [item for item in api.get("/context/agents/C").json()["history"][0]["agents"]
             if item["assessment"] == "affected"]
        root = f"/context/drift/{event}/agents/B"
        assert api.get(root + "/severity").json()["severity"] == demo["agents"]["B"]["severity"]
        assert api.get(root + "/patch").json()["patch"] == demo["agents"]["B"]["patch"]
        remediation = api.get(root + "/remediation").json()
        assert remediation["action"] == demo["agents"]["B"]["remediation"]
        assert remediation["status"]["patch_delivery"]
        brief = api.get(f"/context/drift/{event}/agents/C/remediation").json()["prompt"]
        assert "RE-PLAN" in remediation["prompt"] and "Revise the affected steps" in remediation["prompt"]
        assert "RE-BRIEF" in brief and "keeping the current plan" in brief
        for prompt in (remediation["prompt"], brief):
            assert all(value in prompt for value in
                       ("PaymentResult", "TransactionResult", demo["baseline"], demo["manifest"], "Payment.java"))
        assert api.get(f"/context/drift/{event}/agents/A/remediation").json()["prompt"] is None
        assert api.get("/context/specifications").json() == {"specifications": []}
        validation = api.get("/context/validation?limit=1").json()
        assert validation["report"]["conforms"] and validation["event"]
        assert api.get("/facts/incomplete-provenance").json()["total"] == 0
        events = api.get("/context/events?limit=2&details=false").json()
        older = api.get(f"/context/events?limit=2&before={events['next_before']}").json()
        assert older["events"][-1]["id"] < events["events"][0]["id"]
        event_id = events["events"][-1]["id"]
        assert api.get(f"/context/events/{event_id}").json() == registry.events.event(event_id)
        assert api.get("/context/stream", headers={"Last-Event-ID": "invalid"}).status_code == 400
        checkpoint = registry.acknowledge(remediation["patch"])
        assert api.get(root + "/remediation").json()["status"]["agent_acknowledgement"]["checkpoint"] == checkpoint
        registry.register_specification(
            "audit-trace", project=CTX["Project/finpay"], source_document="file:///requirements.docx",
            version_id="spec-v1", validation_status="validated",
            requirements=[{"id": "audit", "text": "The system shall retain audit events.", "category": "ubiquitous"}])
        specs = api.get("/context/specifications").json()["specifications"]
        assert [(item["id"], item["status"]) for item in specs] == [("audit-trace", "validated")]
        assert "The system shall retain audit events." in api.get("/context/specifications/audit-trace").json()["turtle"]


def test_extension_pairing_reads_project_graph_and_deduplicates_activity(runtime):
    store, registry, demo, _ = runtime
    route = "/workbench/extension"
    with TestClient(create_app(store, context_registry=registry)) as api:
        assert api.post(route + "/pair", headers={"Origin": "https://other.example"}).status_code == 403
        assert api.post(route + "/context", json={"paths": ["Payment.java"]}).status_code == 401
        token = api.post(route + "/pair").json()["token"]
        headers = {"Authorization": "Bearer " + token}
        response = api.post(route + "/context", headers=headers, json={"paths": ["Payment.java"]})
        assert response.status_code == 200, response.text
        graph = response.json()
        assert graph["version"] == demo["manifest"]
        assert any(item["object"] == "TransactionResult" for item in graph["facts"])
        assert all(item["source"] == "file:///Payment.java" for item in graph["facts"])
        assert api.post(route + "/context", headers=headers, json={"paths": ["../Payment.java"]}).status_code == 400
        first = {"run": "a1000000-0000-0000-0000-000000000000", "seq": 1, "type": "plan_ready",
                 "agents": ["developer", "docs"]}
        conflict = {"run": first["run"], "seq": 2, "type": "conflict", "agent": "developer",
                    "severity": {"lower": 0.375, "upper": 0.375}, "findings": ["graph-context-changed"]}
        assignment = {"id": "developer", "role": "Developer", "task": "Update the payment contract",
                      "dependencies": ["docs"], "read_count": 2, "write_count": 1}
        approved = {"run": first["run"], "seq": 3, "type": "plan_approved", "assignments": [assignment]}
        action = {"run": first["run"], "seq": 4, "type": "action", "agent": "developer", "action": "RE-BRIEF"}
        for _ in range(2):
            assert api.post(route + "/events", headers=headers,
                            json={"events": [first, conflict, approved, action]}).status_code == 200
        assert api.post(route + "/events", headers=headers,
                        json={"events": [{**conflict, "prompt": "private"}]}).status_code == 422
        assert api.post(route + "/events", headers=headers,
                        json={"events": [{**first, "assignments": [assignment]}]}).status_code == 422
        result = api.get(route + "/activity").json()
        assert len(result["events"]) == 4
        assert result["run"]["agents"] == {"developer": "recovering", "docs": "planned"}
        assert result["run"]["conflicts"] == result["run"]["actions"] == 1
        developer = result["run"]["agent_details"]["developer"]
        assert developer["assignment"] == assignment
        assert developer["severity"] == {"lower": 0.375, "upper": 0.375}
        assert developer["actions"][0]["action"] == "RE-BRIEF"
        assert api.get("/context/events/" + str(result["events"][0]["id"])).json()["detail"]["action"] == "RE-BRIEF"
        accepted = {"run": first["run"], "seq": 5, "type": "agent_accepted", "agent": "developer",
                    "severity": {"lower": 0, "upper": 0}}
        assert api.post(route + "/events", headers=headers, json={"events": [accepted]}).status_code == 200
        result = api.get(route + "/activity", params={"run": first["run"]}).json()
        developer = result["run"]["agent_details"]["developer"]
        assert developer["severity"]["upper"] == 0 and developer["peak_severity"]["upper"] == 0.375


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is required for extension-to-website integration")
def test_running_extension_engine_links_local_website_with_mocked_model(runtime):
    store, registry, _, _ = runtime
    server, thread, base = _start_server(create_app(store, context_registry=registry))
    route = base + "/workbench/extension"
    try:
        token = httpx.post(route + "/pair").json()["token"]
        program = """
            const assert = require('node:assert/strict');
            const {Run} = require('./src/engine');
            const {WebsiteBridge} = require('./src/website');
            (async () => {
              const bridge = new WebsiteBridge({base: process.argv[1], token: process.argv[2]});
              const path = 'Payment.java';
              const run = new Run({prompt: 'Document the current return type', website: bridge,
                scope: {readable: [path], writable: ['notes.md'], contracts: []},
                readFiles: async paths => Object.fromEntries(paths.map(file => [file, file === path ? 'source' : null])),
                journal: row => bridge.enqueue(row),
                provider: {async generate(kind, input) {
                  if (kind === 'plan') return {criteria: ['Record return type'], agents: [{id: 'documenter',
                    role: 'documentation', task: 'read return type', steps: ['inspect'], reads: [path],
                    writes: ['notes.md'], dependsOn: []}]};
                  if (kind === 'review') return {concerns: []};
                  const fact = input.websiteGraphContext.facts.find(fact => fact.predicate.endsWith('/returnType'));
                  assert.equal(fact.object, 'TransactionResult');
                  return {summary: 'done', steps: ['inspect'], edits: [{path: 'notes.md', content: fact.object}]};
                }}});
              try {
                await run.prepare();
                await run.execute({shareAssignments: true});
                assert.equal(run.accepted.get('notes.md').content, 'TransactionResult');
                for (let i = 0; bridge.pending.length && i < 50; i++) await new Promise(resolve => setTimeout(resolve, 100));
                assert.equal(bridge.pending.length, 0, 'Telemetry queue did not drain');
              } finally { bridge.close(); }
            })().catch(error => { console.error(error); process.exitCode = 1; });
        """
        extension = Path(__file__).resolve().parents[1] / "context-atlas-vscode"
        result = subprocess.run(["node", "-e", program, base, token], cwd=extension, text=True,
                                capture_output=True, timeout=25, check=False)
        assert result.returncode == 0, result.stderr
        activity = httpx.get(route + "/activity").json()
        assert activity["runs"][0]["agents"] == {"documenter": "accepted"}
        assert activity["runs"][0]["state"] == "review_ready"
        assert activity["run"]["agent_details"]["documenter"]["assignment"]["task"] == "read return type"
        assert activity["run"]["agent_details"]["documenter"]["fact_count"] > 0
        assert "TransactionResult" not in str(activity)
    finally:
        server.should_exit = True
        thread.join(10)


def test_manual_trigger_uses_a_new_committed_change(runtime):
    store, registry, demo, folder = runtime
    source = folder / "source"
    repo = Repo(source)
    author = Actor("Monitoring fixture", "monitoring-test@example.test")
    (source / "Payment.java").write_text(JAVA.replace("RESULT", "PaymentResult"))
    repo.index.add(["Payment.java"])
    commit = repo.index.commit("Restore previous API", author=author, committer=author)
    engine = Orchestrator(registry, source, folder / "state", seed_path="context.ttl")
    with TestClient(create_app(store, context_registry=registry, orchestrator=engine)) as api:
        event_id = api.get("/context/drift").json()["assessments"][0]["id"]
        old_endpoint = f"/context/drift/{event_id}/agents/B/remediation"
        old_prompt = api.get(old_endpoint).json()["prompt"]
        assert old_prompt and demo["manifest"] in old_prompt
        result = api.post("/context/orchestrate?revision=HEAD")
        assert result.status_code == 200
        assert result.json()["commit_sha"] == commit.hexsha
        current = api.get("/context/version").json()["current"]["version"]
        assert current == "git-" + commit.hexsha and current != demo["manifest"]
        assert api.get(old_endpoint).json()["prompt"] == old_prompt
        assert api.post("/context/orchestrate?revision=HEAD").json()["duplicate"]


def test_generic_sparql_is_read_only_bounded_and_typed_by_form(runtime):
    store, registry, _, _ = runtime
    with TestClient(create_app(store, context_registry=registry)) as api:
        response = api.post("/sparql", json={"query": "SELECT ?n WHERE { VALUES ?n { 1 2 3 } }", "limit": 2})
        assert response.json() == {"rows": [{"n": "1"}, {"n": "2"}], "limit": 2, "truncated": True}
        assert api.post("/sparql", json={"query": "ASK { VALUES ?n { 1 } }"}).json()["rows"] == [{"boolean": True}]
        for query in [
            "INSERT DATA { <urn:s> <urn:p> <urn:o> }",
            "SELECT malformed",
            "SELECT * FROM <https://example.invalid/data> WHERE { ?s ?p ?o }",
            "SELECT * WHERE { FILTER EXISTS { SERVICE <https://example.invalid/query> { ?s ?p ?o } } }",
        ]:
            assert api.post("/sparql", json={"query": query}).status_code == 400
        assert api.post("/sparql", json={"query": "ASK {}", "limit": 1001}).status_code == 422
    with TestClient(create_app(store, query_timeout=0.001)) as api:
        assert api.post("/sparql", json={"query": "ASK {}"}).status_code == 504


def test_predefined_queries_follow_asserted_edges_and_source_evidence(tmp_path):
    from rdflib import Graph, Literal
    from rdflib.namespace import RDFS

    from contextgraph.assertions import evidence, observe

    def partition(turtle):
        return Graph().parse(data="@prefix ctx: <http://context.example.org/> . "
                                  "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> . " + turtle,
                             format="turtle")

    store = ContractStore(tmp_path / "quads")
    structural = partition("""
        ctx:orders a ctx:Service ; rdfs:label "listOrders" ;
            ctx:definedIn <file:///ofbiz/applications/order/services.xml> ;
            ctx:dependsOn ctx:catalog .
        ctx:catalog a ctx:Service ; rdfs:label "catalogQuery" .
        ctx:ledger a ctx:Entity ; rdfs:label "Ledger" .
    """)
    source = "file:///ofbiz/applications/order/services.xml"
    observe(structural, (CTX.orders, RDFS.label, Literal("listOrders")),
            evidence(CTX.Parser, source, "2026-01-01T00:00:00Z", 1, "deterministic", "line 18", atLine=18))
    store.load_graph(structural, "urn:ofbiz_structural")
    store.load_graph(partition('''
        ctx:flow a ctx:DAG ; rdfs:label "orders_pipeline" ; ctx:hasTask ctx:sync .
        ctx:sync a ctx:Task ; ctx:dependsOn ctx:upstream .
    '''), "urn:airflow")
    store.load_graph(partition('''
        ctx:runbook a ctx:Document ; rdfs:label "Order runbook" .
        ctx:license a ctx:Contract ; rdfs:label "License" .
    '''), "urn:document_semantic")
    store.load_graph(partition('ctx:agreement a ctx:Contract ; rdfs:label "Order agreement" .'), "urn:cuad")
    store.load_graph(partition('''
        ctx:upstream ctx:invokesService ctx:orders .
        ctx:runbook ctx:mentionsService ctx:orders .
        ctx:agreement ctx:mentionsEntity ctx:ledger .
    '''), "urn:bridges")
    try:
        with TestClient(create_app(store)) as api:
            assert api.get("/services/order").json()["rows"] == [{"service": "listOrders"}]
            assert api.get("/services/dependencies?service=listOrders").json()["rows"] == [
                {"dependency": str(CTX.catalog), "via": str(CTX.dependsOn), "label": "catalogQuery"}
            ]
            assert api.get("/dags/for-service?service=listOrders").json()["rows"] == [{"dag": "orders_pipeline"}]
            assert api.get("/documents/for-service?service=listOrders").json()["rows"][0]["document"] == str(CTX.runbook)
            assert api.get("/contracts/for-entity?entity=Ledger").json()["rows"][0]["contract"] == str(CTX.agreement)
            assert api.get("/documents/for-service?service=listOrder").json()["rows"] == []
            graph = api.get("/graph/nodes", params={"source": "applications/ORDER"}).json()
            assert [item["id"] for item in graph["nodes"]] == [str(CTX.orders)]
            witnesses = api.get("/assertions", params={"subject": str(CTX.orders), "predicate": str(RDFS.label),
                                                     "graph": "urn:ofbiz_structural"}).json()
            assert witnesses["assertions"][0]["source"] == source
            rows = api.get("/facts/incomplete-provenance?limit=200").json()["facts"]
            assert any(row.get("predicate") == CTX.dependsOn.n3() and row.get("object") == CTX.catalog.n3() for row in rows)
    finally:
        store.close()
