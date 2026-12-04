"""End-to-end smoke test for the Bookshop sample project."""

from fastapi.testclient import TestClient

from contextgraph.contract_api import create_app
from contextgraph.contract_store import ContractStore
from contextgraph.drift.registry import ContextRegistry
from scripts.demo_bookshop import apply_checkout_patch, run_lab


def test_bookshop_exercises_command_center_workflow(tmp_path):
    out = tmp_path / "bookshop"
    report = run_lab(out)
    assert {agent: result["remediation"] for agent, result in report["agents"].items()} == {
        "A": "CONTINUE", "B": "RE-PLAN", "C": "RE-BRIEF",
    }
    store = ContractStore(out / "quads")
    try:
        registry = ContextRegistry(store)
        with TestClient(create_app(store, context_registry=registry, source_root=out / "source")) as api:
            assert len(api.get("/context/versions").json()["versions"]) == 2
            assert api.get("/context/overview").json()["active_agents"] == ["B", "C"]
            nodes = api.get("/graph/nodes").json()
            assert any(edge.get("displayLabel") == "loads styles shop.css" for edge in nodes["edges"])
            assert any(node["label"] == "bookshop_orders" for node in nodes["nodes"])
            assert any(node["label"] == "Checkout check" for node in nodes["nodes"])
            for filename in ("receipt-policy.pdf", "order-checklist.docx"):
                params = {"source": "file:///docs/" + filename}
                assert api.get("/workbench/source", params=params).json()["document_download"]
                assert api.get("/workbench/document", params=params).status_code == 200
            assert api.get("/context/validation").json()["report"]["conforms"]
    finally:
        store.close()

    assert apply_checkout_patch(out)["status"] == "succeeded"
    assert "PaymentResult" in (out / "agent-work" / "before.md").read_text()
    assert "TransactionResult" in (out / "agent-work" / "after.md").read_text()
    store = ContractStore(out / "quads")
    try:
        registry = ContextRegistry(store)
        assert registry.agent("B")["checkpoint"]["version"] == report["manifest"]
        with TestClient(create_app(store, context_registry=registry)) as api:
            event = api.get("/context/drift").json()["assessments"][0]["id"]
            result = api.get(f"/context/drift/{event}/agents/B/remediation").json()
            assert result["execution"]["state"] == "succeeded"
            assert result["status"]["agent_acknowledgement"]
    finally:
        store.close()
