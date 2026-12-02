"""Git-to-patch regressions using committed sources and the normal parsers."""

from concurrent.futures import ThreadPoolExecutor
import json
import sqlite3
from pathlib import Path

import pytest
from git import Actor, Repo
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import PROV, RDF

from contextgraph.assertions import CTX
from contextgraph.contract_store import ContractStore
from contextgraph.drift.change_detector import detect_changes
from contextgraph.drift.incremental import source_module
from contextgraph.drift.orchestration import Orchestrator
from contextgraph.drift.registry import ContextRegistry, REGISTRY
from contextgraph.drift.versioning import verified_blob
from scripts.demo_drift_orchestration import run_demo
from scripts.orchestrate_drift import main

ACTOR = Actor("Orchestration fixture", "orchestration-fixture@example.test")
SOURCE = "<services><service name='processPayment' engine='entity-auto'/></services>"


def commit(repo, message):
    repo.git.add("--all")
    return repo.index.commit(message, author=ACTOR, committer=ACTOR)


@pytest.fixture
def system(tmp_path):
    root = tmp_path / "repository"
    root.mkdir()
    repo = Repo.init(root)
    store = ContractStore(tmp_path / "quads")
    registry = ContextRegistry(store)
    (root / "services.xml").write_text(SOURCE)
    (root / "stable.properties").write_text("service.enabled=true\n")
    (root / "remove.properties").write_text("deprecated=true\n")
    commit(repo, "Initial deterministic source")
    engine = Orchestrator(registry, root, tmp_path / "state")
    try:
        yield repo, root, engine
    finally:
        store.close()


def test_real_changes_incremental_scope_and_immutable_manifest(system):
    repo, root, engine = system
    previous = engine.run()
    original = verified_blob(engine.artifacts, **previous["rdf"])
    (root / "services.xml").write_text(SOURCE.replace("entity-auto", "group"))
    (root / "stable.properties").rename(root / "renamed source.properties")
    (root / "remove.properties").unlink()
    (root / "new.properties").write_text("new=true\n")
    head = commit(repo, "Modify add remove rename")
    events = detect_changes(root)["changed"]
    assert {row["change_type"] for row in events} == {"A", "D", "M", "R"}
    assert next(row for row in events if row["change_type"] == "R")["old_path"] == "stable.properties"
    # Publication always reads the committed content.
    (root / "services.xml").write_text("<broken")
    result = engine.run(trigger="hook")
    assert result["commit_sha"] == head.hexsha and result["status"] == "complete"
    assert set(result["extraction"]["processed"]) == {"services.xml", "renamed source.properties", "new.properties"}
    assert set(result["extraction"]["removed"]) == {"remove.properties", "stable.properties"}
    assert result["parent_graph"] == "urn:truth-version:" + previous["version_id"]
    graph = engine.registry.graph("urn:ground_truth")
    assert str(graph.value(CTX["Service/processPayment"], CTX.engine)) == "group"
    assert (source_module("remove.properties"), RDF.type, CTX.CodeModule) not in graph
    assert (source_module("renamed source.properties"), RDF.type, CTX.CodeModule) in graph
    assert len(result["source_hashes"]["services.xml"]) == 64
    assert verified_blob(engine.artifacts, **previous["rdf"]) == original
    version = URIRef("urn:truth-version:" + result["version_id"])
    assert str(engine.registry.graph(REGISTRY).value(version, CTX.versionDigest)) == result["rdf"]["sha256"]
    event_count = len(engine.events.rows(event="extraction_completed"))
    assert engine.run()["duplicate"]
    assert len(engine.events.rows(event="extraction_completed")) == event_count


def test_new_commit_keeps_unchanged_witnesses_and_skips_irrelevant_commits(system):
    repo, root, engine = system
    baseline = engine.run()
    graph = engine.registry.graph("urn:ground_truth")
    stable = source_module("stable.properties")
    witness = next(node for node in graph.subjects(RDF.subject, stable) if graph.value(node, RDF.predicate) == RDF.type)
    time = graph.value(witness, PROV.atTime)
    (root / "new.properties").write_text("added=true")
    commit(repo, "One added source")
    result = engine.run()
    assert result["extraction"]["processed"] == ["new.properties"]
    assert "stable.properties" in result["extraction"]["reused"]
    latest = engine.registry.graph("urn:ground_truth")
    assert latest.value(witness, PROV.atTime) == time
    (root / "notes.md").write_text("non-extracted notes")
    commit(repo, "Notes only")
    ignored = engine.run()
    assert ignored["status"] == "ignored" and ignored["version_id"] is None
    assert engine.registry.latest()["version"] == result["version_id"] != baseline["version_id"]


def test_extraction_and_validation_failures_leave_truth_and_allow_descendant(system):
    repo, root, engine = system
    initial = engine.run()
    (root / "services.xml").write_text("<services><malformed></services>")
    invalid = commit(repo, "Break source")
    with pytest.raises(ValueError, match="extraction failed"):
        engine.run()
    assert engine.registry.latest()["version"] == initial["version_id"]
    assert engine.journal.get(invalid.hexsha) is None
    (root / "services.xml").write_text(SOURCE.replace("entity-auto", "group"))
    denied = commit(repo, "Valid RDF but fails project validation")
    engine.shapes = Graph().parse(data=f"""
    @prefix sh: <http://www.w3.org/ns/shacl#> .
    @prefix ctx: <{CTX}> .
    ctx:RequireOldEngine a sh:NodeShape ;
      sh:targetNode <{CTX['Service/processPayment']}> ;
      sh:property [ sh:path ctx:engine ; sh:hasValue "entity-auto" ] .
    """, format="turtle")
    with pytest.raises(ValueError, match="failed SHACL"):
        engine.run()
    assert engine.registry.latest()["version"] == initial["version_id"]
    assert engine.events.rows(event="validation_failed")
    (root / "services.xml").write_text(SOURCE)
    (root / "repair.properties").write_text("repair=true")
    commit(repo, "Restore source and satisfy shapes")
    result = engine.run()
    assert result["status"] == "complete"
    assert engine.journal.get(denied.hexsha)["status"] == "rejected"
    assert engine.journal.get(invalid.hexsha)["status"] == "rejected"
    assert result["parent_graph"] == "urn:truth-version:" + initial["version_id"]


def setup_agent(engine):
    registry = engine.registry
    project = registry.register_project("test", "Test")
    registry.register_agent("B", "Agent B", "consumer", project=project,
                            task=source_module("services.xml"), dependencies=[source_module("services.xml")])
    registry.checkpoint("B")


def test_recover_after_rdf_publication_and_acknowledge_once(system, monkeypatch):
    repo, root, engine = system
    engine.run()
    setup_agent(engine)
    (root / "services.xml").write_text(SOURCE.replace("entity-auto", "group"))
    changed = commit(repo, "Change engine")
    original = engine.journal.transition

    def stop_after_publish(commit_id, previous, status, assessment=None):
        if previous == "prepared":
            raise OSError("simulated interruption after RDF write")
        return original(commit_id, previous, status, assessment)

    monkeypatch.setattr(engine.journal, "transition", stop_after_publish)
    with pytest.raises(OSError, match="interruption"):
        engine.run()
    pending = engine.journal.get(changed.hexsha)
    assert pending["status"] == "prepared" and engine.registry.latest()["version"] == pending["version_id"]
    monkeypatch.setattr(engine.journal, "transition", original)
    result = engine.run()
    assert result["status"] == "complete"
    patch = result["assessment"]["agents"]["B"]["patch"]
    assert patch["previous_context_version"] != patch["new_context_version"] and patch["impact_explanation"]
    assert patch["execution_mode"] == "dry-run" and patch["evidence"]["trigger"]["git"]["commit_sha"] == changed.hexsha
    assert engine.notification_status(patch["patch_id"])["patch_delivery"]["status"] == "queued"
    state = engine.acknowledge(patch["patch_id"])
    assert state["resume_request"]["status"] == "queued"
    assert engine.acknowledge(patch["patch_id"]) == state
    assert len(engine.events.rows(event="agent_acknowledgement")) == 1
    with sqlite3.connect(engine.events.path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM context_events")


def test_concurrent_triggers_share_one_commit_and_hook_is_write_once(system, tmp_path):
    _, root, engine = system
    with ThreadPoolExecutor(max_workers=2) as threads:
        future = [threads.submit(engine.run, trigger=trigger) for trigger in ("hook", "manual")]
        results = [job.result() for job in future]
    assert len({row["version_id"] for row in results}) == 1
    assert sum(bool(row.get("duplicate")) for row in results) == 1
    args = ["--repo", str(root), "--store", str(tmp_path / "quads"), "--state", str(tmp_path / "state"),
            "install-hook"]
    assert main(args) == 0
    hook = root / ".git/hooks/post-commit"
    before = hook.read_bytes()
    assert main(args) == 1 and hook.read_bytes() == before
    assert "run --trigger hook" in before.decode()


def test_demo_uses_actual_source_diff(tmp_path):
    result = run_demo(tmp_path / "demo")
    assert {key: result["agents"][key]["remediation"] for key in "ABC"} == {
        "A": "CONTINUE", "B": "RE-PLAN", "C": "RE-BRIEF"}
    patch = result["agents"]["B"]["patch"]
    assert any(row["new"]["object"]["value"] == "TransactionResult" for row in patch["changed_facts"])
    assert result["extraction"]["processed"] == ["Payment.java"]
    assert "services.xml" in result["extraction"]["reused"]


def test_real_post_commit_hook_runs_from_git(system, tmp_path):
    repo, root, engine = system
    engine.run()
    engine.registry.store.close()
    args = ["--repo", str(root), "--store", str(tmp_path / "quads"), "--state", str(tmp_path / "state"),
            "install-hook"]
    assert main(args) == 0
    (root / "hook.properties").write_text("enabled=true")
    repo.git.add("hook.properties")
    repo.git.execute(["git", "-c", f"user.name={ACTOR.name}", "-c", f"user.email={ACTOR.email}",
                      "commit", "-m", "Invoke real hook"])
    result = engine.journal.get(repo.head.commit.hexsha)
    assert result["status"] == "complete" and result["trigger"]["trigger"] == "hook"


def test_notifier_retry_reuses_assessment_and_rollback_stays_dry(system):
    from contextgraph.drift.notifications import LocalNotifier

    class InterruptedDelivery(LocalNotifier):
        def __init__(self):
            self.calls = []

        def notify(self, operation_id, agent, decision):
            self.calls.append(operation_id)
            return super().notify(operation_id, agent, decision)

        def deliver(self, operation_id, agent, patch):
            self.calls.append(operation_id)
            if self.calls.count(operation_id) == 1:
                raise OSError("adapter unavailable")
            return super().deliver(operation_id, agent, patch)

    repo, root, engine = system
    engine.run()
    setup_agent(engine)
    engine.notifier = InterruptedDelivery()
    file = root / "services.xml"
    file.write_text(SOURCE.replace("entity-auto", "group"))
    head = commit(repo, "Trigger rollback recommendation")
    with pytest.raises(OSError, match="adapter unavailable"):
        engine.run(labels={"B": {"conflicting_code": True}})
    staged = engine.journal.get(head.hexsha)
    assert staged["status"] == "published" and staged["assessment"]
    extraction_events = len(engine.events.rows(event="extraction_completed"))
    final = engine.run()
    patch = final["assessment"]["agents"]["B"]["patch"]
    assert patch["remediation_level"] == "ROLLBACK" and patch["execution_mode"] == "dry-run"
    assert len(engine.events.rows(event="extraction_completed")) == extraction_events
    assert sum("agent_notification" in call for call in engine.notifier.calls) == 1
    assert file.read_text() == SOURCE.replace("entity-auto", "group") and repo.head.commit == head
    with pytest.raises(ValueError, match="confirm external"):
        engine.acknowledge(patch["patch_id"])
    assert engine.acknowledge(patch["patch_id"], external_resolution=True)["resume_request"]["status"] == "queued"


def test_monitor_observes_dirty_files_but_only_publishes_git(system, tmp_path, monkeypatch):
    from scripts import orchestrate_drift

    repo, root, engine = system
    engine.registry.store.close()
    (root / "dirty.properties").write_text("not committed")
    def stop_after_poll(_interval):
        raise KeyboardInterrupt()
    monkeypatch.setattr(orchestrate_drift.time, "sleep", stop_after_poll)
    assert main(["--repo", str(root), "--store", str(tmp_path / "quads"), "--state", str(tmp_path / "state"),
                 "monitor", "--watch-files"]) == 0
    result = engine.journal.get(repo.head.commit.hexsha)
    assert result["trigger"]["trigger"] == "monitor" and "dirty.properties" not in result["source_hashes"]
    assert engine.events.rows(event="worktree_observed")
    reopened = ContractStore(tmp_path / "quads")
    reopened.close()


def test_cached_reference_rebinds_when_its_definition_is_deleted(system):
    repo, root, engine = system
    (root / "Caller.java").write_text('class Caller { void call() { dispatcher.runSync("processPayment"); } }')
    commit(repo, "Add a literal OFBiz service call")
    first = engine.run()
    service = CTX["Service/processPayment"]
    original = engine.registry.graph("urn:ground_truth")
    assert set(original.subjects(CTX.referencesService, service))
    (root / "services.xml").unlink()
    commit(repo, "Remove the service definition")
    result = engine.run()
    assert "Caller.java" in result["extraction"]["reused"]
    graph = engine.registry.graph("urn:ground_truth")
    assert not set(graph.subjects(CTX.referencesService, service))
    assert any(str(obj) == "processPayment" for obj in graph.objects(None, CTX.referencesService))
    assert set(engine.registry.graph("urn:truth-version:" + first["version_id"]).subjects(CTX.referencesService, service))
