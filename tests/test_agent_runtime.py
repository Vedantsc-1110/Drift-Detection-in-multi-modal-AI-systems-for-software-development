import json
from pathlib import Path

import pytest
from rdflib import Graph, Literal
from rdflib.namespace import RDF

from contextgraph.assertions import CTX
from contextgraph.contract_store import ContractStore
from contextgraph.drift.agent_runtime import AgentRuntime
from contextgraph.drift.incremental import source_module
from contextgraph.drift.registry import ContextRegistry
from contextgraph.prob.client import Completion


class Model:
    def complete(self, system, user):
        request = json.loads(user)
        assert "source" in request["inputs"]
        return Completion(json.dumps({"plan": "Review the source", "artifact": "Draft implementation plan"}),
                          "fixture", "model")


def test_read_tracking_checkpoint_and_safe_output(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "Order.java").write_text("class Order {}")
    store = ContractStore(tmp_path / "store")
    try:
        registry = ContextRegistry(store)
        module = source_module("Order.java")
        data = Graph()
        data.add((module, RDF.type, CTX.CodeModule))
        data.add((module, CTX.hasVersion, Literal("abc")))
        registry.publish_ground_truth(data, "v1")
        project = registry.register_project("project", "Project")
        registry.register_agent("A", "Agent A", "Developer", project=project, task=module)
        runtime = AgentRuntime(registry, None, "A", source, tmp_path / "workspace", Model())
        text = runtime.read_artifact("Order.java")
        assert runtime.facts(module)
        checkpoint = runtime.checkpoint()
        assert checkpoint["complete"]
        output = runtime.execute("Plan a change", {"source": text}, "plan.md")
        assert output["artifact"] == (tmp_path / "workspace/plan.md").read_text()
        with pytest.raises(ValueError):
            runtime.execute("Plan", {"source": text}, "../escape")
        with pytest.raises((ValueError, OSError)):
            runtime.read_artifact("../outside")
        assert registry.events.rows(event="agent_artifact")[-1]["detail"]["source_reads"][0]["path"] == "Order.java"
        patch = {"agent_id": "A", "patch_id": "urn:patch:one"}
        registry.events.log("patch_generated", {"patch": patch})
        registry.events.log("patch_delivery", {"agent": "A", "patch_id": patch["patch_id"]})
        assert runtime.pending_patches() == [patch]
        with pytest.raises(ValueError, match="pending context patch"):
            runtime.execute("Plan", {"source": text}, "next.md")
        registry.events.log("agent_acknowledgement", {"agent": "A", "patch_id": patch["patch_id"]})
        assert runtime.pending_patches() == []
    finally:
        store.close()


def test_dependency_lookup_tracks_empty_results_and_rejects_mixed_versions(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    store = ContractStore(tmp_path / "store")
    try:
        registry = ContextRegistry(store)
        data = Graph()
        data.add((CTX.runtimeTask, RDF.type, CTX.Task))
        registry.publish_ground_truth(data, "v1")
        project = registry.register_project("project", "Project")
        registry.register_agent("A", "Agent A", "Developer", project=project, task=CTX.runtimeTask)
        runtime = AgentRuntime(registry, None, "A", source, tmp_path / "workspace", Model())
        assert runtime.facts(CTX.missingService) == []
        data.add((CTX.missingService, RDF.type, CTX.Service))
        registry.publish_ground_truth(data, "v2")
        checkpoint = runtime.checkpoint()
        assert checkpoint["version"] == "v1"
        assert str(CTX.missingService) in checkpoint["missing"]
        assert runtime.facts(CTX.missingService)
        registry.publish_ground_truth(data, "v3")
        assert runtime.facts(CTX.missingService)
        with pytest.raises(ValueError, match="span context versions"):
            runtime.checkpoint()
        assert registry.agent("A")["checkpoint"] == checkpoint
    finally:
        store.close()
