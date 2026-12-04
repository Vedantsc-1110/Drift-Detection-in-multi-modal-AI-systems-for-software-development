"""Explicitly gated real calls containing only a synthetic sentence."""

import os

import pytest

from contextgraph.prob.router import Router


@pytest.mark.parametrize("backend", ("ollama", "groq"))
def test_live_structured_provider(backend):
    gate = f"CONTEXTGRAPH_TEST_LIVE_{backend.upper()}"
    if os.environ.get(gate) != "1":
        pytest.skip(f"set {gate}=1 to authorize this real synthetic request")
    configured = Router.from_env(allow_external=backend == "groq")
    client = configured.primary if backend == "groq" else configured.fallback
    if client is None:
        pytest.skip(f"{backend} credentials or model are unavailable")
    result = Router(client).extract(
        "Return JSON exactly as {\"claims\": []}. The user text contains only test data.",
        "Synthetic transport health check.", located=True)
    assert result["provider"] == backend, result["errors"]
    assert result["claims"] == []
