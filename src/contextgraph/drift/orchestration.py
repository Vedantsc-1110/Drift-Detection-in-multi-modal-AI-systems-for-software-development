"""Publish incremental committed context and deliver evidence-grounded patches."""

from __future__ import annotations

import json
import hashlib
import tempfile
from time import perf_counter
from pathlib import Path, PurePosixPath

from git import Repo
from rdflib import Graph, URIRef

from ..assertions import CTX, utc_now
from ..contract_validate import validate, validate_partitions
from .change_detector import detect_changes
from .drift_pipeline import run_agents
from .incremental import extract_commit, normalize_commit
from .notifications import LocalNotifier
from .patch import NEXT_STEPS
from .registry import REGISTRY, STATE
from .versioning import VersionJournal, immutable_blob, verified_blob


def _turtle(value):
    return Graph().parse(data=value, format="turtle")


def _json_bytes(item):
    return json.dumps(item, sort_keys=True, separators=(",", ":")).encode()


def _decision(result):
    action = result["remediation"]
    severity = result["severity"]
    findings = result.get("findings", [])
    flags = result.get("remediation_inputs", {})
    policy = {
        "REFRESH": "The affected context has low path severity.",
        "RE-BRIEF": "A targeted briefing is the next step under the Revision 2 policy.",
        "RE-PLAN": "The affected plan needs revision under the Revision 2 policy.",
        "ROLLBACK": "Intent validation failed or the caller reported conflicting work.",
        "RESTART": "Multiple conflicting drifts remain and the caller reported no targeted fix.",
    }
    reason = " ".join(item["message"] for item in findings)
    if findings and action in policy:
        reason = f"{policy[action]} {reason}"
    return {"affected_agent": result["agent"], "assessment": result["assessment"],
            "decision_status": result.get("decision_status", "decided"),
            "drift_categories": result["categories"], "severity_score": severity["score"] if severity else None,
            "severity_category": result["path_severity"],
            "severity_bounds": result.get("severity_bounds"),
            "reason": reason or (
                "No relevant drift in the compared checkpoint scope." if action == "CONTINUE" else
                "The checkpoint or evidence is insufficient for a confirmed decision."),
            "evidence": {"findings": findings, "scope": result.get("assessment_evidence"), "policy_inputs": flags,
                         "diagnostics": result.get("diagnostics", [])},
            "invalidated_assumptions": result.get("invalidated_assumptions", []),
            "context_changes": result.get("changes", {}),
            "recommended_action": action if result.get("decision_status") != "deferred" else None,
            "required_next_step": ("Collect the missing dependency or checkpoint evidence and reassess."
                                   if result.get("decision_status") == "deferred" else NEXT_STEPS[action]),
            "execution_mode": "dry-run"}


class CandidateRejected(ValueError):
    """An immutable commit whose extracted source or candidate graph is invalid."""


def _source_directory(value):
    if value is None:
        return None
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or chr(92) in str(value):
        raise ValueError("source directory must be repository-relative")
    return path.as_posix()


class Orchestrator:
    def __init__(self, registry, repo_path, state_dir, *, seed_path=None, shapes=None, notifier=None,
                 documents_dir=None, partitions_dir=None, semantic_documents=False, semantic_router=None,
                 include_file_inventory=False):
        self.registry = registry
        self.repo = Repo(repo_path)
        if self.repo.bare:
            raise ValueError("orchestration requires a Git working tree")
        self.root = Path(self.repo.working_tree_dir).resolve()
        self.journal = VersionJournal(state_dir)
        self.seed_path, self.shapes = seed_path, shapes
        self.sources = {"documents_dir": _source_directory(documents_dir), "partitions_dir": _source_directory(partitions_dir)}
        self.semantic_documents = semantic_documents
        if semantic_documents and not self.sources["documents_dir"]:
            raise ValueError("semantic document extraction requires documents_dir")
        self.semantic_router = semantic_router
        self.include_file_inventory = include_file_inventory
        self.events = registry.events
        self.notifier = notifier if notifier is not None else LocalNotifier()
        self.artifacts = self.journal.directory / "artifacts"

    def event(self, commit, stage, detail, *, agent=None):
        key = f"{commit}:{stage}" if agent is None else f"{commit}:{stage}:{agent}"
        return self.events.log(stage, {"commit_sha": commit, **detail}, key=key)

    def _cache(self, head):
        if not head or not head.get("cache"):
            return {}
        return json.loads(verified_blob(self.artifacts, **head["cache"]))

    def _prepare(self, commit, previous, trigger, labels, proposed, intent_shapes):
        event = detect_changes(self.root, previous.get("last_valid_commit") if previous else None,
                               commit=commit.hexsha)
        event["trigger"] = trigger
        self.event(commit.hexsha, "git_change", event)
        now = utc_now()
        previous_cache = self._cache(previous)
        started = perf_counter()
        try:
            cache, summary, seed = extract_commit(commit, previous_cache, seed_path=self.seed_path,
                                                   timestamp=now, include_file_inventory=self.include_file_inventory,
                                                   **self.sources)
            graph = _turtle(seed) if seed else Graph()
        except (ValueError, SyntaxError) as exc:
            raise CandidateRejected(str(exc)) from exc
        self.event(commit.hexsha, "extraction_completed", summary)
        summary["extraction_seconds"] = perf_counter() - started
        parent = self.registry._graph(REGISTRY).value(STATE, CTX.currentGroundTruth)
        base = {"commit_sha": commit.hexsha, "repository": str(self.root), "trigger": event,
                "store": str(self.registry.store.path.resolve()), "seed_path": self.seed_path, **self.sources,
                "semantic_documents": self.semantic_documents, "file_inventory": self.include_file_inventory,
                "last_valid_commit": commit.hexsha,
                "parent_graph": str(parent) if parent else None, "created_at": now, "extraction": summary}
        if previous_cache and not (summary["processed"] or summary["removed"] or summary["seed_changed"]):
            manifest = {**base, "cache": previous["cache"], "version_id": None}
            self.journal.prepare(manifest, status="ignored")
            self.event(commit.hexsha, "commit_ignored", {"reason": "no relevant source changes"})
            return self.journal.get(commit.hexsha)
        partitions = normalize_commit(self.root, cache, now)
        if self.semantic_documents:
            started = perf_counter()
            partitions = self._semantic_partitions(commit, cache, partitions, now)
            summary["semantic_seconds"] = perf_counter() - started
        started = perf_counter()
        checks = validate_partitions(partitions, pyshacl_check=True)
        summary["validation_seconds"] = perf_counter() - started
        for part in partitions.values():
            graph += part
        graph = self.registry.compose_ground_truth(graph)
        if self.shapes is not None:
            validate_truth = validate(graph, self.shapes)
            checks["project_shapes"] = {k: validate_truth[k] for k in ("conforms", "violations")}
            checks["conforms"] &= validate_truth["conforms"]
        # Rejected attempts can be retried after a correction to the validator or inputs.
        if not checks["conforms"]:
            self.events.log("validation_failed", {"commit_sha": commit.hexsha, "validation": checks})
            raise CandidateRejected("candidate context failed SHACL or graph consistency validation")
        self.event(commit.hexsha, "validation_passed", {"validation": checks})
        rdf = immutable_blob(self.artifacts, graph.serialize(format="turtle", encoding="utf-8"), ".ttl")
        cached = immutable_blob(self.artifacts, _json_bytes(cache), ".json")
        partition_blobs = {name: immutable_blob(self.artifacts, part.serialize(format="turtle", encoding="utf-8"), ".ttl")
                           for name, part in partitions.items()}
        manifest = {**base, "version_id": "git-" + commit.hexsha, "rdf": rdf, "cache": cached,
                    "source_hashes": {path: value["sha256"] for path, value in cache["files"].items()},
                    "partitions": partition_blobs, "labels": labels or {},
                    "proposed": {key: value.serialize(format="turtle") for key, value in (proposed or {}).items()},
                    "intent_shapes": intent_shapes.serialize(format="turtle") if intent_shapes is not None else None}
        self.journal.prepare(manifest)
        return self.journal.get(commit.hexsha)

    def _semantic_partitions(self, commit, cache, partitions, timestamp):
        """Revalidate document claims against the current deterministic graph."""
        from ..prob.corroboration import EvidenceIndex
        from ..prob.documents import process_document
        from ..prob.router import Router
        from ..normalization import add_bridges
        from ..triple_builder import file_uri

        router = self.semantic_router if self.semantic_router is not None else Router.from_env()
        index = EvidenceIndex(partitions["urn:ofbiz_structural"])
        documents = [name for name, row in cache["files"].items()
                     if row.get("partition") == "urn:document_semantic"
                     and PurePosixPath(name).suffix.lower() in {".pdf", ".docx", ".md", ".txt"}]
        graph = partitions.setdefault("urn:document_semantic", Graph())
        grounding = {name: row["sha256"] for name, row in cache["files"].items()
                     if row.get("source")}
        fingerprint = hashlib.sha256(_json_bytes(grounding)).hexdigest()
        with tempfile.TemporaryDirectory(prefix="context-semantic-") as directory:
            for name in sorted(documents):
                row = cache["files"][name]
                if row.get("semantic_grounding") == fingerprint and row.get("semantic_rdf"):
                    graph.parse(data=row["semantic_rdf"], format="turtle")
                    continue
                path = Path(directory) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((commit.tree / name).data_stream.read())
                result = process_document(name, path, router, index, row["extracted_at"],
                                          source_uri=str(file_uri(name)))
                if result["errors"] or not result["model"]:
                    detail = "; ".join(result["errors"]) or "no model response"
                    raise CandidateRejected(f"semantic extraction failed for {name}: {detail}")
                graph += result["graph"]
                row["semantic_rdf"] = result["graph"].serialize(format="turtle")
                row["semantic_grounding"] = fingerprint
        return add_bridges(partitions)

    def _deliver(self, patch, decision):
        patch_id, agent = patch["patch_id"], patch["agent_id"]
        for stage, method, payload in (("agent_notification", self.notifier.notify, decision),
                                       ("patch_delivery", self.notifier.deliver, patch)):
            key = f"{patch_id}:{stage}"
            if self.events.by_key(key) is None:
                receipt = method(key, agent, payload)
                self.events.log(stage, {"patch_id": patch_id, "agent": agent, **receipt}, key=key)

    def _resume(self, row):
        commit, version = row["commit_sha"], row["version_id"]
        data = verified_blob(self.artifacts, **row["rdf"])
        verified_blob(self.artifacts, **row["cache"])
        meta = self.registry._graph(REGISTRY)
        current = meta.value(STATE, CTX.currentGroundTruth)
        named_version = URIRef("urn:truth-version:" + version)
        if row["status"] == "prepared":
            started = perf_counter()
            if current == named_version:
                if str(meta.value(named_version, CTX.versionDigest)) != row["rdf"]["sha256"]:
                    raise ValueError("published ground truth digest differs from the staged version")
            else:
                partitions = ({name: _turtle(verified_blob(self.artifacts, **item))
                               for name, item in row["partitions"].items()} if "partitions" in row else None)
                self.registry.publish_prepared(_turtle(data), row, partitions=partitions)
            self.journal.transition(commit, "prepared", "published")
            self.event(commit, "publication_timing", {"seconds": perf_counter() - started})
        elif current != named_version:
            raise ValueError("assessment recovery requires its published version to be current")
        self.event(commit, "version_published", {key: row[key] for key in
                   ("version_id", "parent_graph", "created_at", "rdf", "source_hashes")})
        report = row["assessment"]
        if report is None:
            started = perf_counter()
            trigger = {"git": row["trigger"], "manifest": row["rdf"]}
            report = run_agents(self.registry, labels=row["labels"], trigger=trigger, log=False,
                                proposed={key: _turtle(value) for key, value in row["proposed"].items()},
                                shapes=_turtle(row["intent_shapes"]) if row["intent_shapes"] else None)
            for result in report["agents"].values():
                result["decision"] = _decision(result)
            self.journal.record_assessment(commit, report)
            self.event(commit, "assessment_timing", {"seconds": perf_counter() - started})
        self.event(commit, "assessment", report)
        started = perf_counter()
        for key, result in report["agents"].items():
            self.event(commit, "severity_decision", {"agent": key, "severity": result["severity"]}, agent=key)
            self.event(commit, "remediation_recommended", result["decision"], agent=key)
            if patch := result["patch"]:
                self.event(commit, "patch_generated", {"patch": patch}, agent=key)
                self._deliver(patch, result["decision"])
        self.event(commit, "notification_timing", {"seconds": perf_counter() - started})
        self.journal.transition(commit, "published", "complete")
        return self.journal.get(commit)

    def _verify_state(self, row):
        if (row["repository"], row["store"], row["seed_path"]) != (
            str(self.root), str(self.registry.store.path.resolve()), self.seed_path,
        ):
            raise ValueError("orchestration state belongs to a different repository, store or seed")
        if any(row.get(key) != path for key, path in self.sources.items()):
            raise ValueError("orchestration state uses a different document or partition source directory")
        if row.get("semantic_documents", False) != self.semantic_documents:
            raise ValueError("orchestration state uses a different semantic document mode")
        if row.get("file_inventory", False) != self.include_file_inventory:
            raise ValueError("orchestration state uses a different file inventory mode")

    def run(self, revision="HEAD", *, trigger="manual", labels=None, proposed=None, intent_shapes=None):
        """Process one commit, or an ordered first-parent backlog through the requested commit."""
        with self.registry._lock:
            requested = str(revision)
            try:
                target = self.repo.commit(revision)
                requested = target.hexsha
                if row := self.journal.get(target.hexsha):
                    self._verify_state(row)
                    if row["status"] in {"complete", "ignored"}:
                        return {**row, "duplicate": True}
                    if row["status"] == "rejected":
                        raise CandidateRejected("commit was rejected and a descendant was processed")
                if staged := self.journal.pending():
                    self._verify_state(staged)
                    completed = self._resume(staged)
                    if staged["commit_sha"] == target.hexsha:
                        return completed
                previous = self.journal.head()
                if previous:
                    self._verify_state(previous)
                    chain = self.repo.git.rev_list("--first-parent", target.hexsha).splitlines()
                    if previous["commit_sha"] not in chain:
                        raise ValueError("requested commit is outside the processed first-parent history")
                    ids = reversed(chain[:chain.index(previous["commit_sha"])])
                else:
                    ids = [target.hexsha]
                for sha in ids:
                    try:
                        row = self._prepare(self.repo.commit(sha), previous, trigger, labels, proposed, intent_shapes)
                    except CandidateRejected as exc:
                        if sha == target.hexsha:
                            raise
                        self.event(sha, "ancestor_rejected", {"reason": str(exc)})
                        # Preserve the last valid source cache across a bad ancestor.
                        rejected = {"commit_sha": sha, "repository": str(self.root),
                                    "store": str(self.registry.store.path.resolve()), "seed_path": self.seed_path, **self.sources,
                                    "semantic_documents": self.semantic_documents,
                                    "last_valid_commit": previous.get("last_valid_commit") if previous else None,
                                    "cache": previous.get("cache") if previous else None,
                                    "version_id": None, "reason": str(exc)}
                        self.journal.prepare(rejected, status="rejected")
                        previous = self.journal.get(sha)
                        continue
                    previous = self._resume(row) if row["status"] == "prepared" else row
                return previous
            except Exception as exc:
                self.events.log("orchestration_failed", {"requested_commit": requested,
                                "error": str(exc), "type": type(exc).__name__})
                raise

    def notification_status(self, patch_id):
        return {stage: self.events.by_key(f"{patch_id}:{stage}") for stage in
                ("agent_notification", "patch_delivery", "agent_acknowledgement", "resume_request")}

    def acknowledge(self, patch_id, *, external_resolution=False):
        """Record a consumer acknowledgment, then queue a resume request once."""
        try:
            return self._acknowledge(patch_id, external_resolution=external_resolution)
        except Exception as exc:
            self.events.log("acknowledgement_failed", {"patch_id": patch_id, "error": str(exc),
                                                      "type": type(exc).__name__})
            raise

    def _acknowledge(self, patch_id, *, external_resolution):
        with self.registry._lock:
            patch = next((item["patch"] for report in self.journal.assessments() for item in report["agents"].values()
                          if item["patch"] and item["patch"]["patch_id"] == patch_id), None)
            if not patch or not self.events.by_key(f"{patch_id}:patch_delivery"):
                raise ValueError("unknown or undelivered patch")
            ack_key, resume_key = f"{patch_id}:agent_acknowledgement", f"{patch_id}:resume_request"
            if self.events.by_key(ack_key) is None:
                meta = self.registry._graph(REGISTRY)
                existing = next(meta.subjects(CTX.appliedPatch, URIRef(patch_id)), None)
                checkpoint = (self.registry.snapshot_info(str(existing)) if existing else
                              self.registry.acknowledge(patch, external_resolution=external_resolution))
                self.events.log("agent_acknowledgement",
                                {"patch_id": patch_id, "agent": patch["agent_id"], "checkpoint": checkpoint},
                                key=ack_key)
            acknowledgement = self.events.by_key(ack_key)
            if self.events.by_key(resume_key) is None:
                checkpoint = acknowledgement["checkpoint"]
                current = self.registry.agent(patch["agent_id"])["checkpoint"]
                if self.registry.latest()["version"] == checkpoint["version"] and current == checkpoint:
                    receipt = self.notifier.request_resume(resume_key, patch["agent_id"], checkpoint)
                else:
                    receipt = {"status": "blocked_stale_checkpoint"}
                self.events.log("resume_request", {"patch_id": patch_id, "agent": patch["agent_id"], **receipt},
                                key=resume_key)
            return self.notification_status(patch_id)
