"""Committed sources reach the existing RDF, assessment and monitoring interfaces."""

import pytest
from fastapi.testclient import TestClient
from docx import Document
from git import Actor, Repo
from rdflib import Graph, Literal
from rdflib.namespace import PROV, RDF

from contextgraph.assertions import CTX, evidence, observe
from contextgraph.contract_api import create_app
from contextgraph.contract_store import ContractStore
from contextgraph.drift.orchestration import Orchestrator
from contextgraph.drift.registry import ContextRegistry


@pytest.fixture
def integrated_context(tmp_path):
    repo = Repo.init(tmp_path / "source", mkdir=True)
    root = tmp_path / "source"
    (root / "documents").mkdir()
    (root / "canonical").mkdir()
    (root / "tasks.ttl").write_text(
        f"@prefix ctx: <{CTX}> . ctx:reviewTask a ctx:Task . ctx:catalogTask a ctx:Task .")
    source_doc = root / "documents/policy.docx"
    author = Actor("Integration fixture", "integration@example.test")

    def write_document(days):
        doc = Document()
        doc.add_heading("Retention policy", level=1)
        doc.add_paragraph(f"[RET-01] The payment system shall retain receipts for {days} days.")
        doc.save(source_doc)

    def commit(message):
        repo.git.add("--all")
        return repo.index.commit(message, author=author, committer=author)

    semantic = Graph()
    fact = (CTX.Settlement, RDF.type, CTX.Module)
    semantic.add(fact)
    semantic.add((CTX.Settlement, CTX.confidence, Literal(1.0)))
    semantic.add((CTX.Settlement, CTX.extractedBy, Literal("fixture")))
    observe(semantic, fact, evidence(CTX.FixtureExtractor, "urn:input:settlement", "2026-01-01T00:00:00Z",
                                    1.0, "deterministic", "line 1"))
    canonical = root / "canonical/ofbiz_semantic.ttl"
    semantic.serialize(canonical, format="turtle")
    write_document(14)
    commit("Baseline document and canonical semantic feed")

    store = ContractStore(tmp_path / "quads")
    try:
        registry = ContextRegistry(store)
        project = registry.register_project("audit", "Audit")
        engine = Orchestrator(registry, root, tmp_path / "state", seed_path="tasks.ttl",
                              documents_dir="documents", partitions_dir="canonical")
        baseline = engine.run()
        document = CTX["Document/documents%2Fpolicy.docx"]
        registry.register_agent("review", "Reviewer", "review", project=project, task=CTX.reviewTask, documents=[document])
        registry.register_agent("catalog", "Catalog", "catalog", project=project, task=CTX.catalogTask)
        for agent in registry.agents():
            registry.checkpoint(agent)

        yield engine, store, write_document, commit, canonical, source_doc, baseline
    finally:
        store.close()


def test_document_change_and_imported_partition_reach_dashboard_api(integrated_context):
    engine, store, write_document, commit, canonical, source_doc, baseline = integrated_context
    registry = engine.registry
    fact = (CTX.Settlement, RDF.type, CTX.Module)
    write_document(45)
    changed = commit("Amend the committed retention requirement")
    write_document(99)
    app = create_app(store, context_registry=registry, orchestrator=engine)
    with TestClient(app) as api:
        response = api.post("/context/orchestrate")
        assert response.status_code == 200, response.json()
        run = response.json()
        assert run["commit_sha"] == changed.hexsha
        assert run["parent_graph"] == "urn:truth-version:" + baseline["version_id"]
        assert run["extraction"]["processed"] == ["documents/policy.docx"]
        assert run["extraction"]["reused"] == ["canonical/ofbiz_semantic.ttl"]
        assert api.get("/context/validation").json()["report"]["conforms"]
        assert {item["id"] for item in api.get("/graph/summary").json()["graphs"]} >= {
            "urn:document_semantic", "urn:ofbiz_semantic", "urn:ground_truth"}
        relations = api.get("/graph/nodes", params={"graph": "urn:document_semantic"}).json()["edges"]
        assert any(edge["predicate"] == str(CTX.hasRequirement) for edge in relations)
        events = api.get("/context/drift").json()["assessments"]
        current = events[0]
        assert current["commit_sha"] == changed.hexsha
        assert api.get(f"/context/drift/{current['id']}/affected-agents").json()["agents"][0]["agent"] == "review"
        assert run["assessment"]["agents"]["catalog"]["assessment"] == "unaffected"
        outcome = run["assessment"]["agents"]["review"]
        assert outcome["categories"] == ["Spec Drift"]
        assert outcome["severity"]["score"] > 0
        patch = api.get(f"/context/drift/{current['id']}/agents/review/patch").json()["patch"]
        assert patch["remediation_level"] == "RE-PLAN"
        assert "45 days" in str(patch["changed_facts"]) and "99 days" not in str(patch["changed_facts"])
        assert patch["evidence"]["findings"][0]["evidence"]
        named = registry.graph("urn:document_semantic")
        assert any(str(uri) == "file:///documents/policy.docx" for uri in named.objects(None, PROV.hadPrimarySource))
        assert any(str(support) == "DIRECT" for support in named.objects(None, CTX.supportType))
        assert fact in registry.graph("urn:ground_truth")

        source_doc.write_bytes(b"invalid DOCX")
        commit("Unreadable document")
        assert api.post("/context/orchestrate").status_code == 409
        assert api.get("/context/version").json()["current"]["version"] == run["version_id"]
        source_doc.unlink()
        canonical.unlink()
        commit("Remove document and feed")
        response = api.post("/context/orchestrate")
        assert response.status_code == 200, response.json()
        assert response.json()["extraction"]["removed"] == ["canonical/ofbiz_semantic.ttl", "documents/policy.docx"]
        assert fact not in registry.graph("urn:ground_truth")
        assert "urn:document_semantic" not in store.graphs()
        assert fact in registry.graph("urn:truth-version:" + baseline["version_id"])
