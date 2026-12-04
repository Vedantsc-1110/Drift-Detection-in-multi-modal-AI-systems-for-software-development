"""Apply delivered patches to an agent's local, versioned working state."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager, closing

from rdflib.compare import to_isomorphic

from .remediation import CONTINUE, REFRESH, RE_BRIEF, RE_PLAN, ROLLBACK, RESTART
from .versioning import immutable_blob, verified_blob


class RemediationExecutor:
    """Immutable work copies and an append-only execution journal per agent.

    The registry acknowledgment and the local state commit can be resumed from
    the prepared event. Agent work is restored by changing the active manifest.
    """

    def __init__(self, runtime):
        self.runtime = runtime
        self.registry = runtime.registry
        self.events = self.registry.events
        self.directory = runtime.workspace / ".remediation"
        if self.directory.is_symlink() or not self.directory.resolve().is_relative_to(runtime.workspace):
            raise ValueError("invalid remediation directory")
        self.directory.mkdir(exist_ok=True)
        self.prefix = f"remediation:{runtime.agent_id}:"

    @contextmanager
    def _lease(self):
        with closing(sqlite3.connect(self.directory / "execution.sqlite", timeout=0)) as db:
            try:
                db.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                    raise ValueError("agent remediation already running") from exc
                raise
            yield

    def state(self):
        return next((row["detail"]["state"] for row in reversed(self.events.rows())
                     if row["event"] in {"agent_work_checkpoint", "remediation_succeeded"}
                     and row["detail"]["agent"] == self.runtime.agent_id), None)

    def _digest(self, graph):
        return str(to_isomorphic(self.registry.graph(graph)).graph_digest())

    def checkpoint(self, plan, artifacts=(), *, assumptions=(), constraints=()):
        """Pin the current registry checkpoint and save immutable work bytes."""
        with self._lease(), self.registry._lock:
            agent = self.registry.agent(self.runtime.agent_id)
            checkpoint = agent["checkpoint"]
            if not checkpoint or not checkpoint["complete"] or checkpoint["version"] != self.registry.latest()["version"]:
                raise ValueError("work checkpoint requires complete current context")
            saved = {}
            for name in artifacts:
                path = (self.runtime.workspace / name).resolve(strict=True)
                if not path.is_relative_to(self.runtime.workspace) or path.is_relative_to(self.directory):
                    raise ValueError("artifact must be inside the agent workspace")
                with path.open("rb") as stream:
                    data = stream.read(1_048_577)
                if len(data) > 1_048_576:
                    raise ValueError("artifact exceeds checkpoint size limit")
                saved[path.relative_to(self.runtime.workspace).as_posix()] = immutable_blob(self.directory, data, ".work")
            state = {"checkpoint": checkpoint["graph"], "version": checkpoint["version"],
                     "digest": self._digest(checkpoint["graph"]), "plan": plan, "artifacts": saved,
                     "assumptions": list(assumptions), "constraints": list(constraints), "brief": None}
            key = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
            self.events.log("agent_work_checkpoint", {"agent": self.runtime.agent_id, "state": state},
                            key=self.prefix + "checkpoint:" + key)
            return state

    def read_work(self, name):
        return verified_blob(self.directory, **self.state()["artifacts"][name])

    def require_settled(self, version):
        """Block drafts while an acknowledged update still needs local recovery."""
        current = (self.registry.agent(self.runtime.agent_id)["checkpoint"] or {}).get("graph")
        for row in self.events.rows(event="remediation_prepared"):
            detail = row["detail"]
            patch = detail.get("patch")
            if (detail["agent"] == self.runtime.agent_id and detail["state"]["version"] == version
                    and patch and not self.events.by_key(self.prefix + patch + ":success")):
                status = self.runtime.orchestrator.notification_status(patch)
                ack = status["agent_acknowledgement"]
                expected = ack["checkpoint"]["graph"] if ack else detail["state"]["checkpoint"]
                if expected == current:
                    raise ValueError("prepared remediation must be recovered before producing a draft")

    def _verify(self, state):
        if self._digest(state["checkpoint"]) != state["digest"]:
            raise ValueError("checkpoint graph digest mismatch")
        for blob in state["artifacts"].values():
            verified_blob(self.directory, **blob)

    def _current(self, patch):
        agent = self.registry.agent(self.runtime.agent_id)
        if (self.registry.latest()["version"] != patch["context_version"]
                or (agent["checkpoint"] or {}).get("graph") != patch["from_checkpoint"]):
            raise ValueError("stale patch")
        if patch not in self.runtime.pending_patches():
            raise ValueError("patch must be delivered to this agent")

    def apply(self, patch, *, validate=None, replan=None, rollback_checkpoint=None, approved=False):
        """Apply one delivered patch. Validators raise or return False on failure."""
        action, patch_id = patch["remediation_level"], patch["patch_id"]
        if patch["agent_id"] != self.runtime.agent_id:
            raise ValueError("patch belongs to a different agent")
        if action == CONTINUE:
            return {"status": "continued", "state": self.state()}
        if action not in {REFRESH, RE_BRIEF, RE_PLAN, ROLLBACK, RESTART}:
            raise ValueError("unknown remediation action")
        key = self.prefix + patch_id
        with self._lease():
            if receipt := self.events.by_key(key + ":success"):
                return receipt
            self.events.log("remediation_started", {"agent": self.runtime.agent_id, "patch": patch_id,
                                                   "action": action})
            try:
                return self._apply(patch, key, validate, replan, rollback_checkpoint, approved)
            except Exception as exc:
                self.events.log("remediation_failed", {"agent": self.runtime.agent_id, "patch": patch_id,
                                                      "action": action, "error": type(exc).__name__})
                raise

    def _apply(self, patch, key, validate, replan, rollback_checkpoint, approved):
        action = patch["remediation_level"]
        if (action in {ROLLBACK, RESTART} or patch.get("review_required")) and approved is not True:
            raise ValueError("explicit approval required")
        if action == RESTART:
            flags = patch.get("remediation_inputs", {})
            if (len(set(patch.get("drift_type", ()))) < 2
                    or flags.get("targeted_fix_possible") is not False
                    or not (flags.get("conflicting_drifts") or flags.get("conflicting_code"))):
                raise ValueError("restart requires multiple conflicting drifts with no targeted recovery")
        prepared = self.events.by_key(key + ":prepared")
        if prepared is None:
            with self.registry._lock:
                self._current(patch)
                before = self.state()
                if before is None or before["checkpoint"] != patch["from_checkpoint"]:
                    raise ValueError("no work checkpoint for the patch's starting context")
                self._verify(before)
                truth = self.registry.graph("urn:truth-version:" + patch["context_version"])
            candidate = dict(before)
            candidate.update(version=patch["context_version"], changes=patch["graph_updates"])
            invalidated = patch.get("invalidated_assumptions", [])
            rejected = {entry["assumption"] for entry in invalidated}
            candidate["assumptions"] = [item for item in candidate["assumptions"] if item not in rejected]
            if action != REFRESH:
                candidate["brief"] = {name: patch.get(name) for name in (
                    "summary", "evidence", "invalidated_assumptions", "changed_facts",
                    "added_facts", "removed_facts", "changed_dependencies")}
            if action == ROLLBACK:
                restore = next((row["detail"]["state"] for row in reversed(self.events.rows(event="agent_work_checkpoint"))
                                if row["detail"]["agent"] == self.runtime.agent_id
                                and row["detail"]["state"]["checkpoint"] == rollback_checkpoint), None)
                if restore is None:
                    raise ValueError("unknown agent rollback checkpoint")
                self._verify(restore)
                candidate.update(plan=restore["plan"], artifacts=restore["artifacts"],
                                 restored_from=restore["checkpoint"])
            if action == RESTART:
                candidate.update(plan=None, artifacts={})
            if action in {RE_PLAN, RESTART}:
                if replan is None:
                    raise ValueError("a replanner is required")
                candidate["plan"] = replan({**candidate, "plan": None}, patch, truth)
                if not isinstance(candidate["plan"], str) or not candidate["plan"].strip():
                    raise ValueError("replanner returned no plan")
            if action in {RE_PLAN, ROLLBACK, RESTART} and validate is None:
                raise ValueError("post-remediation validator required")
            if validate is not None and validate(candidate, truth) is not True:
                raise ValueError("post-remediation validation failed")
            with self.registry._lock:
                self._current(patch)
                self.events.log("remediation_prepared", {"agent": self.runtime.agent_id, "state": candidate,
                                                        "patch": patch["patch_id"]},
                                key=key + ":prepared")
        else:
            candidate = prepared["state"]
        self._verify(candidate)
        with self.registry._lock:
            receipt = self.runtime.orchestrator.notification_status(patch["patch_id"])
            if not receipt["agent_acknowledgement"]:
                self._current(patch)
            receipt = self.runtime.orchestrator.acknowledge(
                patch["patch_id"], external_resolution=action in {ROLLBACK, RESTART})
            checkpoint = receipt["agent_acknowledgement"]["checkpoint"]
            current = self.registry.agent(self.runtime.agent_id)["checkpoint"]
            if current["graph"] != checkpoint["graph"]:
                raise ValueError("acknowledged remediation was superseded by a newer checkpoint")
            candidate.update(checkpoint=checkpoint["graph"], digest=self._digest(checkpoint["graph"]))
            result = {"status": "succeeded", "agent": self.runtime.agent_id, "action": action,
                      "patch": patch["patch_id"], "state": candidate}
            self.events.log("remediation_succeeded", result, key=key + ":success")
            return result
