"""Committed documents must be re-extracted before a version is published."""

import json

import pytest
from docx import Document
from git import Actor, Repo
from rdflib.namespace import RDF

from contextgraph.assertions import CTX
from contextgraph.contract_store import ContractStore
from contextgraph.drift.orchestration import CandidateRejected, Orchestrator
from contextgraph.drift.registry import ContextRegistry
from contextgraph.prob.client import OllamaClient
from contextgraph.prob.router import Router


@pytest.mark.parametrize("extension", ["docx", "pdf"])
def test_document_commit_inference_and_failed_retry(tmp_path, monkeypatch, extension):
    monkeypatch.setattr("contextgraph.prob.ner.extract_entities", lambda text: [])
    repo = Repo.init(tmp_path / "repo", mkdir=True)
    root = tmp_path / "repo"
    docs = root / "docs"
    docs.mkdir()
    path = docs / f"policy.{extension}"
    author = Actor("Test", "test@example.test")

    def commit(text):
        if extension == "docx":
            document = Document()
            document.add_paragraph(text)
            document.save(path)
        else:
            from reportlab.pdfgen.canvas import Canvas
            canvas = Canvas(str(path))
            canvas.drawString(50, 700, text)
            canvas.save()
        repo.index.add([f"docs/policy.{extension}"])
        return repo.index.commit("policy change", author=author, committer=author)

    sent = []

    def complete(payload):
        source = json.loads(payload["messages"][1]["content"])["source_spans"][0]
        sent.append(source["text"])
        claim = {"subject": f"docs/policy.{extension}", "predicate": "hasConstraint", "object": source["text"],
                 "evidence": [source["text"]], "span_ids": [source["id"]], "confidence": 0.7}
        return {"model": "test", "message": {"content": json.dumps({"claims": [claim]})}}

    first = commit("Requests must retain invoices.")
    store = ContractStore(tmp_path / "quads")
    try:
        engine = Orchestrator(ContextRegistry(store), root, tmp_path / "state", documents_dir="docs",
                              semantic_documents=True, semantic_router=Router(OllamaClient("local", transport=complete)))
        first_version = engine.run(first.hexsha)
        second = commit("Requests must retain receipts.")
        second_version = engine.run(second.hexsha)
        assert first_version["version_id"] != second_version["version_id"]
        assert sent == ["Requests must retain invoices.", "Requests must retain receipts."]
        current = engine.registry._graph("urn:document_semantic")
        assert second_version["status"] == "complete"
        assert (CTX[f"Document/docs%2Fpolicy.{extension}"], CTX.hasConstraint, None) in current
        from contextgraph.drift.incremental import extract_commit, normalize_commit
        cached, _, _ = extract_commit(second, {}, timestamp=second_version["created_at"], documents_dir="docs")
        clean = normalize_commit(root, cached, second_version["created_at"])
        clean = engine._semantic_partitions(second, cached, clean, second_version["created_at"])
        subject = CTX[f"Document/docs%2Fpolicy.{extension}"]
        assert set(current.objects(subject, CTX.hasConstraint)) == set(
            clean["urn:document_semantic"].objects(subject, CTX.hasConstraint))

        third = commit("Requests must retain statements.")
        engine.semantic_router = Router(None)
        with pytest.raises(CandidateRejected, match="semantic extraction failed"):
            engine.run(third.hexsha)
        assert engine.registry.latest()["version"] == second_version["version_id"]
    finally:
        store.close()
