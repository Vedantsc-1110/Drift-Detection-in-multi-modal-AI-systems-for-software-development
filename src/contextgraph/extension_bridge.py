"""Local VS Code pairing, project graph excerpts, and append-only agent telemetry."""

import hashlib
import secrets
import time
from threading import Lock
from typing import Annotated, Literal

from fastapi import HTTPException, Query, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from .monitoring import current_version, require_local_origin
from .triple_builder import file_uri

AGENT = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{0,39}$")]
RUN = r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$"
VERSION = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$"
ACTIVITY = Literal[
    "planning_started", "plan_ready", "plan_approved", "planning_failed", "plan_files_unavailable",
    "agent_started", "agent_accepted", "agent_failed", "agent_blocked", "conflict", "action", "cancelled",
    "review_required", "review_resolved", "review_ready", "run_failed", "changes_applied", "apply_failed",
    "corrective_prompt_sent", "corrective_response_received", "graph_context_loaded", "graph_context_changed",
]


class GraphRequest(BaseModel):
    paths: list[Annotated[str, Field(min_length=1, max_length=220)]] = Field(max_length=32)


class SeverityRange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lower: float = Field(ge=0, le=1, allow_inf_nan=False)
    upper: float = Field(ge=0, le=1, allow_inf_nan=False)


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: AGENT
    role: str | None = Field(default=None, max_length=120)
    task: str | None = Field(default=None, max_length=420)
    dependencies: list[AGENT] = Field(default_factory=list, max_length=4)
    read_count: int = Field(ge=0, le=32)
    write_count: int = Field(ge=0, le=32)


class Activity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run: str = Field(pattern=RUN)
    seq: int = Field(ge=1, le=10000)
    type: ACTIVITY
    client_time: AwareDatetime | None = None
    agent: AGENT | None = None
    agents: list[AGENT] | None = Field(default=None, max_length=4)
    action: Literal["RE-BRIEF", "RE-PLAN", "ROLLBACK", "TERMINATE"] | None = None
    severity: SeverityRange | None = None
    graph_version: str | None = Field(default=None, pattern=VERSION)
    model: str | None = Field(default=None, pattern=VERSION)
    assignments: list[Assignment] | None = Field(default=None, max_length=4)
    fact_count: int | None = Field(default=None, ge=0, le=48)
    file_count: int | None = Field(default=None, ge=0, le=5000)
    attempt: int | None = Field(default=None, ge=0, le=4)
    review_count: int | None = Field(default=None, ge=0, le=12)
    findings: list[Literal["stale-input", "out-of-scope", "duplicate-edit", "peer-conflict",
                          "protected-contract", "semantic-review", "graph-context-changed"]] | None = Field(
                              default=None, max_length=12)


class ActivityBatch(BaseModel):
    events: list[Activity] = Field(min_length=1, max_length=30)


def activity_summary(events):
    grouped = {}
    for row in events:
        grouped.setdefault(row["detail"]["run"], []).append(row)
    return [_summarize_run(run_id, rows) for run_id, rows in grouped.items()]


def _summarize_run(run_id, rows):
    run = {"id": run_id, "last_seen": max(row["timestamp"] for row in rows), "agents": {},
           "agent_details": {}, "conflicts": 0, "actions": 0, "state": "observed"}
    for row in sorted(rows, key=lambda item: item["detail"]["seq"]):
        detail = row["detail"]
        kind, agent = detail["type"], detail.get("agent")
        stamp = detail.get("client_time", row["timestamp"])
        for name in detail.get("agents", []):
            run["agents"].setdefault(name, "planned")
        for assignment in detail.get("assignments", []):
            name = assignment["id"]
            run["agents"].setdefault(name, "planned")
            run["agent_details"].setdefault(name, {})["assignment"] = assignment
        if agent:
            record = run["agent_details"].setdefault(agent, {})
            record["last_activity"] = stamp
            run["agents"].setdefault(agent, "planned")
            if kind.startswith("agent_"):
                run["agents"][agent] = kind.removeprefix("agent_")
            if kind == "agent_started":
                record.setdefault("started_at", stamp)
            if kind == "agent_accepted":
                record["proposed_files"] = detail.get("file_count")
            if kind == "action":
                action = detail.get("action")
                record.setdefault("actions", []).append({"action": action, "at": stamp, "event": row["id"]})
                run["agents"][agent] = "terminated" if action == "TERMINATE" else "recovering"
            if kind == "graph_context_loaded":
                record["graph_version"] = detail.get("graph_version")
                record["fact_count"] = detail.get("fact_count")
            if "severity" in detail:
                record["severity"] = detail["severity"]
                record["severity_event"] = row["id"]
                previous = record.get("peak_severity")
                if previous is None or detail["severity"]["upper"] > previous["upper"]:
                    record["peak_severity"] = detail["severity"]
            if kind == "conflict":
                record["conflicts"] = record.get("conflicts", 0) + 1
        if kind == "conflict":
            run["conflicts"] += 1
        if kind == "action":
            run["actions"] += 1
        if kind in {"planning_started", "plan_ready", "plan_approved", "planning_failed", "plan_files_unavailable",
                    "review_ready", "run_failed", "cancelled", "changes_applied", "apply_failed"}:
            run["state"] = kind
        if kind in {"cancelled", "run_failed"}:
            for name, state in run["agents"].items():
                if state in {"planned", "started", "recovering"}:
                    run["agents"][name] = "stopped"
        if detail.get("graph_version"):
            run["graph_version"] = detail["graph_version"]
        if kind == "planning_started":
            run.update(started_at=stamp, model=detail.get("model"), inventory_files=detail.get("file_count"))
        if kind == "review_ready":
            run.update(proposed_files=detail.get("file_count"), review_items=detail.get("review_count"))
        if kind == "changes_applied":
            run["applied_files"] = detail.get("file_count")
    return run


def attach_extension_bridge(app, registry, prefix, iri, edge_props, store):
    # Pairing tokens are scoped to this app instance. Restarting the server invalidates them.
    paired, lock = {}, Lock()

    def configured():
        version = current_version(registry)
        if version is None:
            raise HTTPException(409, "Open an imported or versioned project before pairing VS Code.")
        return version

    def authorize(request):
        configured()
        require_local_origin(request)
        kind, _, value = request.headers.get("authorization", "").partition(" ")
        if kind.lower() != "bearer" or len(value) != 43:
            raise HTTPException(401, "Pair this extension with the workspace again.")
        with lock:
            if paired.get(hashlib.sha256(value.encode()).digest(), 0) <= time.monotonic():
                raise HTTPException(401, "Pair this extension with the workspace again.")

    @app.post("/workbench/extension/pair")
    def pair(request: Request):
        require_local_origin(request)
        version = configured()
        token = secrets.token_urlsafe(32)
        now = time.monotonic()
        with lock:
            for digest, expires in list(paired.items()):
                if expires <= now:
                    del paired[digest]
            if len(paired) >= 32:
                raise HTTPException(429, "Too many active connections in this workspace.")
            paired[hashlib.sha256(token.encode()).digest()] = now + 24 * 60 * 60
        return {"token": token, "version": version["version"]}

    @app.post("/workbench/extension/context")
    def context(body: GraphRequest, request: Request):
        authorize(request)
        version = configured()
        paths = sorted(set(body.paths))
        if any(not path or "\\" in path or any(part in {"", ".", ".."} for part in path.split("/"))
               or any(ord(char) < 32 or char == ":" for char in path) for path in paths):
            raise HTTPException(400, "Use repository-relative source paths.")
        if not paths:
            return {"version": version["version"], "facts": [], "truncated": False}
        sources = " ".join(iri(str(file_uri(path))) for path in paths)
        predicates = " ".join("ctx:" + prop for prop in sorted(set(edge_props) | {"returnType", "engine"}))
        query = prefix + f"""SELECT DISTINCT ?source ?subject ?predicate ?object WHERE {{
          VALUES ?source {{ {sources} }}
          GRAPH {iri(version["version_graph"])} {{
            {{ ?subject (ctx:definedIn|prov:hadPrimarySource) ?source }}
            UNION {{ ?witness a rdf:Statement ; rdf:subject ?subject ; prov:hadPrimarySource ?source }}
            ?subject ?predicate ?object .
            VALUES ?predicate {{ rdf:type rdfs:label {predicates} }}
            FILTER NOT EXISTS {{ ?subject a rdf:Statement }}
            FILTER(isIRI(?subject) && (isIRI(?object) || isLiteral(?object)))
            FILTER(STRLEN(STR(?object)) <= 280)
          }}
        }}
        ORDER BY (IF(?predicate IN (ctx:returnType, ctx:dependsOn, ctx:invokesService, ctx:implements), 0, 1))
                 ?source ?subject ?predicate ?object LIMIT 49"""
        rows = store.sparql(query)
        return {"version": version["version"], "facts": rows[:48], "truncated": len(rows) > 48}

    @app.post("/workbench/extension/events")
    def receive(body: ActivityBatch, request: Request):
        authorize(request)
        for event in body.events:
            if event.type.startswith("agent_") and event.agent is None:
                raise HTTPException(422, "Agent activity requires an agent ID.")
            if event.assignments is not None and event.type != "plan_approved":
                raise HTTPException(422, "Assignments are only accepted after plan approval.")
            if event.severity and event.severity.lower > event.severity.upper:
                raise HTTPException(422, "Severity bounds are reversed.")
        for event in body.events:
            payload = event.model_dump(exclude_none=True, mode="json")
            registry.events.log("extension_activity", payload, key=f"extension:{event.run}:{event.seq}")
        return {"accepted": len(body.events)}

    @app.get("/workbench/extension/activity")
    def activity(run: Annotated[str | None, Query(pattern=RUN)] = None):
        if not current_version(registry):
            return {"available": False, "runs": [], "events": []}
        recent = registry.events.read(kind="extension_activity", limit=300)
        summaries = activity_summary(recent)[:20]
        selected = run or (summaries[0]["id"] if summaries else None)
        events = registry.events.read(kind="extension_activity", run=selected, limit=200) if selected else []
        detail = _summarize_run(selected, events) if events else None
        return {"available": True, "runs": summaries, "run": detail, "events": events}
