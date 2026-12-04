"""HTTP views over context checkpoints, validation and persisted audit events."""

from __future__ import annotations

import asyncio
import json
from typing import Annotated

from fastapi import HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from rdflib import Literal, URIRef
from rdflib.namespace import PROV, RDF

from .assertions import CTX
from .contract_store import GRAPH_FILES
from .contract_validate import validate_partitions
from .drift.drift_detector import _keep, triple_json
from .drift.registry import REGISTRY, TRUTH, identifier
from .drift.remediation_prompt import build_remediation_prompt
from .drift.sparql_diff import exact_changes, reconcile_blank_objects

PAGE = Annotated[int, Query(ge=1, le=200)]
CURSOR = Annotated[int | None, Query(ge=1, le=2**53-1)]
SOURCE_GRAPHS = (*GRAPH_FILES, "urn:bridges")


def require_local_origin(request: Request):
    """Reject browser-initiated mutations from other origins on the local API."""
    origin = request.headers.get("origin")
    if origin is not None and origin != f"{request.url.scheme}://{request.url.netloc}":
        raise HTTPException(403, "cross-origin context mutation is disabled")


def current_version(registry):
    if registry is not None:
        try:
            return registry.latest()
        except ValueError:
            pass
    return None


def public_graphs(store, registry):
    known = set(store.graphs())
    return ([str(TRUTH)] if current_version(registry) else []) + [uri for uri in SOURCE_GRAPHS if uri in known]


def _newest(log, kind=None):
    rows = log.read(kind=kind, limit=1) if log else []
    return rows[0] if rows else None


def _assessment_row(event):
    detail = event["detail"]
    return {"id": event["id"], "timestamp": event["timestamp"], "version": detail["ground_truth"]["version"],
            "commit_sha": detail.get("commit_sha") or detail.get("trigger", {}).get("git", {}).get("commit_sha"),
            "agents": [{"agent": name, "assessment": result["assessment"], "categories": result["categories"],
                        "path_severity": result["path_severity"], "score": (result["severity"] or {}).get("score"),
                        "remediation": result["remediation"], "patch_id": (result["patch"] or {}).get("patch_id"),
                        "decision_status": result.get("decision_status",
                                                      "deferred" if result["assessment"] == "indeterminate" else "decided")}
                       for name, result in detail["agents"].items()]}


def _version_graph(registry, value):
    if registry is None:
        raise HTTPException(404, "context version is unavailable")
    try:
        return registry.graph("urn:truth-version:" + identifier(value))
    except (ValueError, KeyError) as exc:
        raise HTTPException(404, "unknown context version") from exc


def _statistics(store, registry, edge_props):
    scopes = public_graphs(store, registry)
    chosen = [str(TRUTH)] if str(TRUTH) in scopes else scopes
    if not chosen:
        return {"entities": 0, "relationships": 0, "graphs": chosen}
    graphs = " ".join(f"<{uri}>" for uri in chosen)
    predicates = ", ".join(CTX[prop].n3() for prop in edge_props)
    base = f"VALUES ?g {{ {graphs} }}"
    entities = store.sparql(f"""SELECT (COUNT(DISTINCT ?s) AS ?n) WHERE {{
      {base} GRAPH ?g {{ ?s a ?kind . FILTER(isIRI(?s) && ?kind NOT IN ({RDF.Statement.n3()},
        {CTX.ExtractionObservation.n3()}, {CTX.ProbabilisticClaim.n3()}, {CTX.BridgeCandidate.n3()},
        {PROV.Entity.n3()})) }} }}""")
    relationships = store.sparql(f"""SELECT (COUNT(*) AS ?n) WHERE {{ {{ SELECT DISTINCT ?s ?p ?o WHERE {{
      {base} GRAPH ?g {{ ?s ?p ?o . FILTER(isIRI(?s) && isIRI(?o) && ?p IN ({predicates})) }} }} }} }}""")
    return {"entities": int(entities[0]["n"]), "relationships": int(relationships[0]["n"]),
            "graphs": chosen}


def attach_monitoring(app, store, registry, edge_props, *, orchestrator=None):
    log = registry.events if registry is not None else None

    @app.get("/context/version")
    def version():
        return {"current": current_version(registry)}

    @app.get("/context/versions")
    def versions(limit: PAGE = 50, offset: Annotated[int, Query(ge=0, le=10000)] = 0):
        if registry is None:
            return {"versions": []}
        rows = store.sparql(f"""SELECT ?graph ?version ?created_at ?parent ?commit ?sha256 WHERE {{
          GRAPH <{REGISTRY}> {{
            ?graph a <{CTX.Checkpoint}> ; <{CTX.contextVersion}> ?version ;
              <{PROV.generatedAtTime}> ?created_at .
            FILTER(STRSTARTS(STR(?graph), "urn:truth-version:"))
            OPTIONAL {{ ?graph <{CTX.parentContextVersion}> ?parent }}
            OPTIONAL {{ ?graph <{CTX.gitCommit}> ?commit }}
            OPTIONAL {{ ?graph <{CTX.versionDigest}> ?sha256 }}
          }}
        }} ORDER BY DESC(?created_at) ?graph LIMIT {limit} OFFSET {offset}""")
        return {"versions": rows}

    @app.get("/context/compare")
    def compare(previous: str, latest: str, limit: PAGE = 50):
        old, new = _version_graph(registry, previous), _version_graph(registry, latest)
        old_rows, new_rows = set(filter(_keep(old), old)), set(filter(_keep(new), new))
        added, removed = reconcile_blank_objects(new_rows - old_rows, old_rows - new_rows, new, old)
        changes = exact_changes(added, removed)
        return {"previous": previous, "latest": latest, "counts": {k: len(v) for k, v in changes.items()},
                "limit_per_kind": limit, "additions": list(map(triple_json, changes["additions"][:limit])),
                "removals": list(map(triple_json, changes["removals"][:limit])),
                "modifications": [{"old": triple_json((s, p, old)), "new": triple_json((s, p, new))}
                                  for s, p, old, new in changes["modifications"][:limit]]}

    @app.get("/context/agents/{agent_id}")
    def agent(agent_id: str, limit: PAGE = 20):
        if registry is None:
            raise HTTPException(404, "agent registry is unavailable")
        try:
            entry = registry.agent(agent_id)
        except (ValueError, KeyError) as exc:
            raise HTTPException(404, "unknown agent") from exc
        history = [_assessment_row(row) for row in log.read(kind="assessment", agent=agent_id, limit=limit)]
        for row in history:
            row["agents"] = [result for result in row["agents"] if result["agent"] == agent_id]
        return {"agent": entry, "history": history}

    @app.get("/context/drift")
    def drift(limit: PAGE = 30, before: CURSOR = None, agent: str | None = None):
        return {"assessments": [_assessment_row(row) for row in log.read(
            kind="assessment", before=before, agent=agent, limit=limit)] if log else []}

    def assessment(event_id):
        row = log.event(event_id) if log else None
        if row is None or row["event"] != "assessment":
            raise HTTPException(404, "unknown assessment")
        return row

    def verdict(event_id, agent):
        row = assessment(event_id)
        if agent not in row["detail"]["agents"]:
            raise HTTPException(404, "agent is not in the assessment")
        return row["detail"]["agents"][agent]

    @app.get("/context/drift/{event_id}")
    def event_detail(event_id: int):
        return assessment(event_id)

    @app.get("/context/drift/{event_id}/affected-agents")
    def affected(event_id: int):
        result = _assessment_row(assessment(event_id))
        return {"agents": [row for row in result["agents"] if row["assessment"] == "affected"]}

    @app.get("/context/drift/{event_id}/agents/{agent_id}/severity")
    def severity(event_id: int, agent_id: str):
        item = verdict(event_id, agent_id)
        return {"severity": item["severity"], "bounds": item.get("severity_bounds")}

    @app.get("/context/drift/{event_id}/agents/{agent_id}/remediation")
    def remediation(event_id: int, agent_id: str):
        item = verdict(event_id, agent_id)
        patch = item.get("patch")
        status = ("agent_notification", "patch_delivery", "agent_acknowledgement", "resume_request")
        receipts = {kind: log.by_key(f"{patch['patch_id']}:{kind}") for kind in status} if patch else {}
        if patch and not receipts["agent_acknowledgement"]:
            checkpoint = registry.graph(str(REGISTRY)).value(predicate=CTX.appliedPatch, object=URIRef(patch["patch_id"]))
            if checkpoint:
                receipts["agent_acknowledgement"] = {"agent": agent_id, "patch_id": patch["patch_id"],
                                                     "checkpoint": registry.snapshot_info(str(checkpoint))}
        deferred = item.get("decision_status") == "deferred" or item["assessment"] == "indeterminate"
        return {"action": item["remediation"], "decision": item.get("decision"), "patch": patch,
                "prompt": build_remediation_prompt(patch, action=item["remediation"], deferred=deferred),
                "decision_status": "deferred" if deferred else "decided",
                "execution": log.remediation_status(agent_id, patch["patch_id"]) if patch else None,
                "status": receipts}

    @app.get("/context/drift/{event_id}/agents/{agent_id}/patch")
    def context_patch(event_id: int, agent_id: str):
        return {"patch": verdict(event_id, agent_id).get("patch")}

    @app.get("/context/specifications")
    def specifications(limit: PAGE = 50):
        rows = store.sparql(f"""SELECT ?id ?specification ?version ?status ?project WHERE {{
          GRAPH <{REGISTRY}> {{ ?series <{CTX.currentSpecification}> ?specification }}
          GRAPH <urn:spec_registry> {{ ?specification <{CTX.sourceIdentifier}> ?id ;
            <{CTX.hasVersion}> ?version ; <{CTX.validationStatus}> ?status ; <{CTX.inProject}> ?project }}
        }} ORDER BY ?id LIMIT {limit}""")
        return {"specifications": rows}

    @app.get("/context/events")
    def events(limit: PAGE = 50, before: CURSOR = None, details: bool = True):
        rows = list(reversed(log.read(before=before, limit=limit))) if log else []
        return {"events": rows if details else [{**{key: row[key] for key in ("id", "timestamp", "event")},
                            "commit_sha": row["detail"].get("commit_sha"),
                            "agent": row["detail"].get("agent"), "version": row["detail"].get("version_id")}
                           for row in rows], "next_before": rows[0]["id"] if len(rows) == limit else None}

    @app.get("/context/events/{event_id}")
    def timeline_details(event_id: int):
        row = log.event(event_id) if log else None
        if row is None:
            raise HTTPException(404, "unknown audit event")
        return row

    @app.get("/context/stream")
    async def stream(request: Request, after: Annotated[int, Query(ge=0, le=2**53-1)] = 0):
        if log is None:
            raise HTTPException(404, "event log is unavailable")
        header = request.headers.get("last-event-id", "")
        if header and (len(header) > 16 or not header.isascii() or not header.isdecimal() or int(header) >= 2**53):
            raise HTTPException(400, "invalid event cursor")

        async def generate():
            cursor = max(after, int(header) if header else 0)
            yield "retry: 2500\n\n"
            while not await request.is_disconnected():
                rows = await asyncio.to_thread(log.read, after=cursor, limit=100)
                for row in rows:
                    cursor = row["id"]
                    data = json.dumps({key: row[key] for key in ("id", "timestamp", "event")})
                    yield f"id: {cursor}\ndata: {data}\n\n"
                if len(rows) < 100:
                    yield ": heartbeat\n\n"
                    await asyncio.sleep(1)

        return StreamingResponse(generate(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/graph/statistics")
    def statistics():
        return _statistics(store, registry, edge_props)

    def available_partitions():
        if current_version(registry):
            return {str(TRUTH): store.graph(str(TRUTH))}
        return {uri: store.graph(uri) for uri in SOURCE_GRAPHS if uri in store.graphs()}

    def validation_report():
        candidates = [row for kind in ("validation_passed", "validation_failed")
                      if (row := _newest(log, kind))]
        if candidates:
            row = max(candidates, key=lambda item: item["id"])
            return {"report": row["detail"]["validation"], "event": row["id"],
                    "commit_sha": row["detail"].get("commit_sha"), "scope": "orchestration candidate"}
        return {"report": validate_partitions(available_partitions(), pyshacl_check=True), "event": None,
                "scope": "currently available graphs"}

    @app.get("/context/validation")
    def validation(limit: PAGE = 100):
        result = validation_report()
        report = result["report"]
        for container in (report, report.get("pyshacl", {}), report.get("project_shapes", {})):
            if "violations" in container:
                container["violation_count"] = len(container["violations"])
                container["violations"] = container["violations"][:limit]
        return result

    @app.get("/facts/incomplete-provenance")
    def missing_provenance(limit: PAGE = 100):
        version = current_version(registry)
        checked = _newest(log, "validation_passed")
        if checked and version and version["version"] == "git-" + str(checked["detail"].get("commit_sha")):
            report = checked["detail"]["validation"]
        else:
            report = validate_partitions(available_partitions())
        rows = [item for item in report["violations"] if "provenance" in item["message"].lower()]
        return {"facts": rows[:limit], "total": len(rows), "scope": "currently available graphs"}

    @app.get("/context/overview")
    def overview():
        version = current_version(registry)
        latest = _newest(log, "assessment")
        profiles = [registry.agent(key) for key in registry.agents()] if registry else []
        active = []
        if latest and version and latest["detail"]["ground_truth"]["version"] == version["version"]:
            observed = latest["detail"]["agents"]
            active = [profile["agent_id"] for profile in profiles if (item := observed.get(profile["agent_id"]))
                      and item["assessment"] == "affected"
                      and (item.get("checkpoint") or {}).get("graph") == (profile["checkpoint"] or {}).get("graph")]
        extraction = [row for name in ("extraction_completed", "validation_failed", "orchestration_failed", "version_published")
                      if (row := _newest(log, name))]
        latest_extraction = max(extraction, key=lambda item: item["id"], default=None)
        recent = _newest(log)
        return {"version": version, "agent_count": len(profiles), "agents": profiles,
                "active_drift": len(active), "active_agents": active,
                "latest_extraction": ({key: latest_extraction[key] for key in ("id", "event", "timestamp")}
                                      if latest_extraction else None),
                "latest_event_id": recent["id"] if recent else 0, "stream_available": log is not None,
                "statistics": statistics()}

    if orchestrator is not None:
        @app.post("/context/orchestrate")
        def orchestrate(request: Request, revision: str = "HEAD"):
            require_local_origin(request)
            try:
                return orchestrator.run(revision, trigger="api")
            except Exception as exc:
                raise HTTPException(409, str(exc)) from exc
