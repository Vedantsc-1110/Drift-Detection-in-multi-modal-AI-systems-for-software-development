"""Mocked providers and assertion-level provenance in production entry points."""

import io
import json
import urllib.error

from rdflib import Graph, Literal
from rdflib.namespace import PROV, RDF

import prob

from contextgraph.prob import code_semantic, documents
from contextgraph.prob.client import _opener
from contextgraph.prob.client import OllamaClient
from contextgraph.prob.corroboration import CTX
from contextgraph.prob.groq_client import GroqClient
from contextgraph.prob.router import Router
from contextgraph.prob.ttl_output import merge_graphs, validate_prob_graph


def _claim():
    return {"subject": "Order", "predicate": "businessPurpose", "object": "Fulfil orders", "confidence": 0.7}


def _located_claim():
    return {**_claim(), "evidence": ["module: Order"], "span_ids": ["m1"]}


def _groq(content, model="reported-groq"):
    return {"model": model, "choices": [{"message": {"content": content}}]}


def _ollama(content, model="configured-qwen"):
    return {"model": model, "message": {"content": content}}


def test_retries_transient_http_errors_and_uses_reported_model(monkeypatch):
    calls, delays = [], []

    def transport(request, timeout):
        calls.append((request, timeout))
        if len(calls) == 1:
            raise urllib.error.HTTPError(request.full_url, 429, "rate limited",
                                         {"Retry-After": "1"}, io.BytesIO())
        return io.BytesIO(json.dumps(_groq(json.dumps({"claims": [_claim()]}))).encode())

    monkeypatch.setattr(_opener, "open", transport)
    monkeypatch.setattr("contextgraph.prob.client.time.sleep", delays.append)
    result = Router(GroqClient(model="requested-groq", api_key="fixture-key", timeout=1.5)).extract("sys", "user")
    assert len(calls) == 2 and [timeout for _, timeout in calls] == [1.5, 1.5]
    assert delays == [1]
    assert json.loads(calls[0][0].data)["model"] == "requested-groq"
    assert result["model"] == "groq:reported-groq" and result["provider"] == "groq"
    assert result["claims"][0]["confidence"] == 0.7


def test_malformed_response_envelope_and_claim_schema_fall_back():
    fallback = OllamaClient("local-config", transport=lambda payload: _ollama(json.dumps([_claim()]), "local-actual"))
    for body in ({"choices": []}, _groq("not json"), _groq('[{"confidence": 99}]'),
                 _groq('{"claims": [], "claims": null}'), _groq(None)):
        response = Router(GroqClient(transport=lambda _, body=body: body), fallback).extract("sys", "user")
        assert response["model"] == "ollama:local-actual"
        assert len(response["claims"]) == 1 and response["errors"]
    response = Router(GroqClient(transport=lambda _: _groq('{"claims": []}')), fallback).extract("sys", "user")
    assert response["model"] == "groq:reported-groq" and not response["claims"] and not response["errors"]


def test_permanent_http_error_is_not_retried_and_diagnostic_excludes_body():
    calls = []

    def denied(payload):
        calls.append(payload)
        raise urllib.error.HTTPError("https://example.invalid", 401, "private-token", {}, io.BytesIO(b"private-token"))

    primary = GroqClient(transport=denied, attempts=4)
    fallback = OllamaClient("local", transport=lambda _: _ollama("[]"))
    response = Router(primary, fallback).extract("sys", "user")
    assert len(calls) == 1 and "401" in response["errors"][0]
    assert "private-token" not in str(response)


def test_offline_uses_env_configured_ollama_without_a_groq_call(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("OLLAMA_MODEL", "qwen-fixture:test-tag")
    monkeypatch.setenv("OLLAMA_HOST", "http://localhost:11435/")
    monkeypatch.setenv("OLLAMA_TIMEOUT_SECONDS", "3")
    requests = []

    def api(request, timeout):
        requests.append(request)
        assert timeout == 3 and request.full_url == "http://localhost:11435/api/chat"
        assert json.loads(request.data)["model"] == "qwen-fixture:test-tag"
        return io.BytesIO(json.dumps({"message": {"content": json.dumps({"claims": [_located_claim()]})}}).encode())

    monkeypatch.setattr(_opener, "open", api)
    result = code_semantic.extract_module_semantics("Order", Graph(), generated_at="2026-01-01T00:00:00Z")
    graph = result["graph"]
    record = next(graph.subjects(RDF.type, CTX.ProbabilisticClaim))
    assert len(requests) == 1
    assert graph.value(record, CTX.modelProvider) == Literal("ollama")
    assert graph.value(record, CTX.modelId) == Literal("qwen-fixture:test-tag")
    assert graph.value(record, CTX.originalConfidence) == Literal(0.7)
    assert graph.value(record, PROV.wasGeneratedBy) == CTX.OllamaLLMExtractor


def test_both_unavailable_preserves_deterministic_document_and_cli_sidecar(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "mock-key")
    monkeypatch.setenv("OLLAMA_MODEL", "local-test")
    monkeypatch.setenv("LLM_MAX_ATTEMPTS", "1")

    def unavailable(request, timeout):
        raise TimeoutError("private-token")

    monkeypatch.setattr(_opener, "open", unavailable)
    source = tmp_path / "source.md"
    source.write_text("# Procurement policy")
    result = documents.process_document("source", source)
    assert not result["scored"] and len(result["errors"]) == 1
    assert "private-token" not in str(result["errors"])
    assert (CTX["Document/source"], RDF.type, CTX.Document) in result["graph"]
    assert not list(result["graph"].subjects(RDF.type, CTX.ProbabilisticClaim))
    assert not code_semantic.extract_module_semantics("Order", Graph())["graph"]
    facts = tmp_path / "facts.jsonl"
    facts.write_text(json.dumps({"kind": "service", "id": str(CTX.placeOrder),
                                "props": {"name": "placeOrder"}, "prov": {"file": "source.xml"}}))
    out = tmp_path / "proposals.jsonl"
    out.write_text("existing review")
    assert prob.main(["propose", "--source", "source.xml", "--facts", str(facts), "--out", str(out)]) == 3
    assert out.read_text() == "existing review"


def test_partial_valid_batch_preserves_valid_claims_from_actual_provider():
    payload = {"claims": [_claim(), {**_claim(), "confidence": "bad"}]}
    primary = GroqClient(transport=lambda _: _groq(json.dumps(payload)))
    fallback = OllamaClient("local", transport=lambda _: _ollama("[]"))
    response = Router(primary, fallback).extract("sys", "user")
    assert response["provider"] == "groq"
    assert len(response["claims"]) == len(response["errors"]) == 1


def test_merging_runs_preserves_each_assertion_and_compatible_node_metadata():
    graphs = []
    for model, score in (("groq-test", 0.4), ("groq-second-test", 0.8)):
        client = GroqClient(transport=lambda _, model=model, score=score:
                            _groq(json.dumps({"claims": [{**_located_claim(), "confidence": score}]}), model))
        result = code_semantic.extract_module_semantics("Order", Graph(), Router(client),
                                                        "2026-01-01T00:00:00Z")
        graphs.append(result["graph"])
    merged = merge_graphs(graphs)
    assert validate_prob_graph(merged) == []
    model_scores = {str(merged.value(record, CTX.modelId)): float(merged.value(record, CTX.originalConfidence))
                    for record in merged.subjects(RDF.type, CTX.ProbabilisticClaim)}
    assert model_scores == {"groq-test": 0.4, "groq-second-test": 0.8}
