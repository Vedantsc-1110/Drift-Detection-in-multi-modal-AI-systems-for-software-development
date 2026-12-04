"""Local state transitions plus a real commit, detector and outbox integration."""

import json

import pytest
from rdflib import Graph, Literal
from rdflib.namespace import RDF

from contextgraph.assertions import CTX
from contextgraph.contract_store import ContractStore
from contextgraph.drift.agent_runtime import AgentRuntime
from contextgraph.drift.registry import ContextRegistry
from contextgraph.prob.client import Completion


class Consumer:
    """Fault-injectable acknowledgment transport using the real registry."""

    def __init__(self, registry):
        self.registry = registry
        self.patches = {}
        self.fail = False

    def notification_status(self, key):
        return {"agent_acknowledgement": self.registry.events.by_key(key + ":ack")}

    def acknowledge(self, key, *, external_resolution):
        if not self.notification_status(key)["agent_acknowledgement"]:
            checkpoint = self.registry.acknowledge(self.patches[key], external_resolution=external_resolution)
            self.registry.events.log("agent_acknowledgement", {"patch_id": key, "checkpoint": checkpoint},
                                     key=key + ":ack")
        if self.fail:
            raise TimeoutError("lost acknowledgment response")
        return self.notification_status(key)


class Model:
    def complete(self, system, user):
        state = json.loads(user).get("working_context", {})
        return Completion(json.dumps({"plan": "Draft", "artifact": json.dumps(state, sort_keys=True)}),
                          "fixture", "echo")


@pytest.fixture
def scenario(tmp_path):
    store = ContractStore(tmp_path / "quads")
    registry = ContextRegistry(store)
    project = registry.register_project("demo", "Demo")
    graph = Graph()
    graph.add((CTX.service, RDF.type, CTX.CodeModule))
    graph.add((CTX.service, CTX.hasVersion, Literal("old")))
    registry.publish_ground_truth(graph, "old")
    registry.register_agent("a", "Agent", "Developer", project=project, task=CTX.service)
    registry.checkpoint("a")
    consumer = Consumer(registry)
    runtime = AgentRuntime(registry, consumer, "a", tmp_path / "source", tmp_path / "agent", Model())
    executor = runtime.remediation()
    (runtime.workspace / "work.md").write_text("archived work")
    executor.checkpoint("verified earlier plan", ["work.md"])
    registry.checkpoint("a")
    (runtime.workspace / "work.md").write_text("reusable")
    initial = executor.checkpoint("old plan", ["work.md"], assumptions=["urn:old"])
    graph.set((CTX.service, CTX.hasVersion, Literal("new")))
    registry.publish_ground_truth(graph, "new")

    def deliver(action, suffix="", **fields):
        patch = {"agent_id": "a", "patch_id": f"urn:patch:{action}{suffix}", "remediation_level": action,
                 "context_version": "new", "from_checkpoint": initial["checkpoint"],
                 "graph_updates": {"insertions": ['<urn:s> <urn:p> "new" .'], "deletions": []},
                 "invalidated_assumptions": [{"assumption": "urn:old"}],
                 "drift_type": ["Code Drift", "Spec Drift"], "summary": "New contract",
                 "remediation_inputs": {"targeted_fix_possible": False, "conflicting_drifts": True}}
        patch.update(fields)
        consumer.patches[patch["patch_id"]] = patch
        registry.events.log("patch_generated", {"patch": patch})
        registry.events.log("patch_delivery", {"agent": "a", "patch_id": patch["patch_id"]})
        return patch

    try:
        yield runtime, executor, initial, consumer, deliver
    finally:
        store.close()


@pytest.mark.parametrize("action,expected,retained", [
    ("CONTINUE", "old plan", 1), ("REFRESH", "old plan", 1), ("RE-BRIEF", "old plan", 1),
    ("RE-PLAN", "new plan", 1), ("ROLLBACK", "old plan", 1), ("RESTART", "new plan", 0),
])
def test_actions(scenario, action, expected, retained):
    runtime, executor, initial, _, deliver = scenario
    patch = deliver(action)
    outcome = executor.apply(
        patch, approved=True, rollback_checkpoint=initial["checkpoint"],
        replan=lambda state, patch, graph: "new plan",
        validate=lambda state, graph: str(graph.value(CTX.service, CTX.hasVersion)) == "new")
    state = outcome["state"]
    assert state["plan"] == expected and len(state["artifacts"]) == retained
    if action == "CONTINUE":
        assert state == initial and len(runtime.registry.snapshots("a")) == 2
        return
    assert state["version"] == "new" and state["assumptions"] == []
    assert executor.apply(patch, approved=True) == outcome
    if retained:
        assert executor.read_work("work.md") == b"reusable"
    draft = runtime.execute("Produce an updated draft", {}, "next.txt")
    assert '"new" .' in json.loads(draft["artifact"])["changes"]["insertions"][0]


def test_conflicting_updates_and_timeout_recovery(scenario):
    runtime, executor, _, consumer, deliver = scenario
    patch = deliver("RE-PLAN")
    competing = deliver("REFRESH", "other")

    def replan(state, patch, truth):
        with pytest.raises(ValueError, match="already running"):
            executor.apply(competing)
        return "replacement"

    consumer.fail = True
    with pytest.raises(TimeoutError):
        executor.apply(patch, replan=replan, validate=lambda *_: True)
    assert executor.state()["plan"] == "old plan"
    with pytest.raises(ValueError, match="must be recovered"):
        runtime.execute("Draft", {}, "blocked.md")
    consumer.fail = False
    assert executor.apply(patch)["state"]["plan"] == "replacement"
    with pytest.raises(ValueError, match="stale"):
        executor.apply(competing)


def test_failed_rollback_corruption_and_approval(scenario):
    _, executor, initial, _, deliver = scenario
    patch = deliver("ROLLBACK")
    with pytest.raises(ValueError, match="approval"):
        executor.apply(patch)
    with pytest.raises(ValueError, match="validation failed"):
        executor.apply(patch, approved=True, rollback_checkpoint=initial["checkpoint"], validate=lambda *_: False)
    blob = initial["artifacts"]["work.md"]
    (executor.directory / blob["file"]).write_bytes(b"corruption")
    with pytest.raises(ValueError, match="checksum"):
        executor.apply(patch, approved=True, rollback_checkpoint=initial["checkpoint"], validate=lambda *_: True)
    assert executor.state() == initial


def test_restart_rejects_available_targeted_recovery(scenario):
    _, executor, initial, _, deliver = scenario
    with pytest.raises(ValueError, match="no targeted recovery"):
        executor.apply(deliver("RESTART", remediation_inputs={"targeted_fix_possible": True}), approved=True)
    assert executor.state() == initial


def test_rollback_activates_earlier_work_without_overwriting_drafts(scenario):
    runtime, executor, initial, _, deliver = scenario
    first = runtime.registry.snapshots("a")[0]["graph"]
    result = executor.apply(deliver("ROLLBACK"), approved=True, rollback_checkpoint=first,
                            validate=lambda state, graph: state["plan"] == "verified earlier plan")
    assert result["state"]["restored_from"] == first
    assert executor.read_work("work.md") == b"archived work"
    assert (runtime.workspace / "work.md").read_bytes() == b"reusable"
    assert result["state"]["checkpoint"] not in {initial["checkpoint"], first}


def test_commit_patch_changes_agent_output_and_preserves_work(tmp_path):
    from git import Actor, Repo
    from contextgraph.drift.orchestration import Orchestrator
    from scripts.demo_drift_orchestration import JAVA, XML, SEED

    root = tmp_path / "source"
    repo = Repo.init(root, mkdir=True)
    actor = Actor("Fixture", "fixture@example.test")
    java = root / "Payment.java"
    java.write_text(JAVA.replace("RESULT", "PaymentResult"))
    (root / "services.xml").write_text(XML)
    (root / "context.ttl").write_text(SEED)

    def commit(message):
        repo.index.add(["Payment.java", "services.xml", "context.ttl"])
        repo.index.commit(message, author=actor, committer=actor)

    commit("Old signature")
    store = ContractStore(tmp_path / "store")
    try:
        registry = ContextRegistry(store)
        engine = Orchestrator(registry, root, tmp_path / "state", seed_path="context.ttl")
        engine.run()
        project = registry.register_project("demo", "Demo")
        runtimes = {}
        for name, task, entity in (("worker", CTX.checkoutTask, CTX.checkout),
                                   ("catalog", CTX.catalogTask, CTX.catalog)):
            registry.register_agent(name, name, "Developer", project=project, task=task, entities=[entity])
            registry.checkpoint(name)
            runtime = AgentRuntime(registry, engine, name, root, tmp_path / name, Model())
            (runtime.workspace / "notes.txt").write_bytes(b"review notes")
            runtime.remediation().checkpoint("Review PaymentResult" if name == "worker" else "Review catalog",
                                             ["notes.txt"])
            runtimes[name] = runtime
        worker, catalog = runtimes["worker"], runtimes["catalog"]
        before = json.loads(worker.execute("Draft", {}, "before.json")["artifact"])
        catalog_before = catalog.remediation().state()
        java.write_text(JAVA.replace("RESULT", "TransactionResult"))
        commit("Change signature")
        report = engine.run()
        assert report["assessment"]["agents"]["catalog"]["assessment"] == "unaffected"
        [patch] = worker.pending_patches()
        result = worker.remediation().apply(
            patch, replan=lambda state, patch, graph: "Review TransactionResult",
            validate=lambda state, graph: any(str(value) == "TransactionResult" for value in graph.objects()))
        assert result["status"] == "succeeded"
        assert catalog.remediation().state() == catalog_before
        after = json.loads(worker.execute("Draft", {}, "after.json")["artifact"])
        assert "TransactionResult" in json.dumps(after["changes"])
        assert "TransactionResult" not in json.dumps(before)
        preserved = sum(len(runtime.remediation().read_work("notes.txt")) for runtime in runtimes.values())
        print(json.dumps({"action": result["action"], "before": before["plan"], "after": after["plan"],
                          "catalog": "unaffected", "preserved_artifacts": 2, "preserved_bytes": preserved,
                          "restart_all_active_artifacts": 0, "restart_all_active_bytes": 0}))
        assert preserved == 24
    finally:
        store.close()
