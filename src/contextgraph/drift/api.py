"""Read agent context and run deterministic assessments from the existing local API."""

from html import escape
from itertools import islice
from typing import Annotated

from fastapi import HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from rdflib import Graph

from .drift_pipeline import run_agents
from .registry import identifier
from .drift_detector import triple_json
from ..monitoring import current_version, require_local_origin


def attach_context_routes(app, registry, *, shapes=None):
    @app.get("/context/agents")
    def agents():
        return {"ground_truth": current_version(registry),
                "agents": [registry.agent(agent_id) for agent_id in registry.agents()]}

    @app.get("/context/agents/{agent_id}/snapshots")
    def snapshots(agent_id: str):
        try:
            return {"snapshots": registry.snapshots(agent_id)}
        except (KeyError, ValueError) as exc:
            raise HTTPException(404, "unknown agent") from exc

    @app.get("/context/specifications/{spec_id}")
    def specification(spec_id: str, version: int | None = None):
        try:
            spec = registry.specification(spec_id, version)
            return {"specification": str(spec.identifier), "turtle": spec.serialize(format="turtle")}
        except (ValueError, KeyError) as exc:
            raise HTTPException(404, "unknown specification") from exc

    @app.get("/context/agents/{agent_id}/snapshots/{checkpoint}")
    def snapshot(agent_id: str, checkpoint: int, limit: Annotated[int | None, Query(ge=1, le=200)] = None):
        try:
            graph = f"urn:agent:{identifier(agent_id)}:checkpoint_{checkpoint}"
            metadata = registry.snapshot_info(graph)
            data = registry.graph(graph)
            if limit is not None:
                return {"metadata": metadata, "total_triples": len(data),
                        "facts": list(map(triple_json, islice(data, limit)))}
            return {"metadata": metadata, "turtle": data.serialize(format="turtle")}
        except (ValueError, KeyError) as exc:
            raise HTTPException(404, "unknown checkpoint") from exc

    @app.post("/context/assess")
    def assess(request: Request, payload: dict | None = None):
        require_local_origin(request)
        payload = payload or {}
        try:
            proposed = {key: Graph().parse(data=value, format="turtle")
                        for key, value in payload.get("proposed", {}).items()}
            return run_agents(registry, labels=payload.get("labels"), proposed=proposed, shapes=shapes,
                              trigger={"source": "local API"})
        except (AttributeError, ValueError, SyntaxError, TypeError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/context/dashboard", response_class=HTMLResponse)
    def dashboard():
        status = agents()
        history = registry.events.rows(limit=20)
        assessments = registry.events.rows(limit=1, event="assessment")
        latest_assessment = assessments[-1]["detail"] if assessments else {}
        verdicts = (latest_assessment.get("agents", {}) if
                    latest_assessment.get("ground_truth") == status["ground_truth"] else {})
        cells = []
        for profile in status["agents"]:
            key = profile["agent_id"]
            checkpoint = profile["checkpoint"]
            verdict = verdicts.get(key, {})
            if (verdict.get("checkpoint") or {}).get("graph") != (checkpoint or {}).get("graph"):
                verdict = {}
            values = (profile["name"], profile["role"], checkpoint["version"] if checkpoint else "No checkpoint",
                      "Complete" if checkpoint and checkpoint["complete"] else "Incomplete",
                      ", ".join(verdict.get("categories", ())) or verdict.get("assessment", "Pending assessment"),
                      "Deferred" if verdict.get("assessment") == "indeterminate" else verdict.get("remediation", "—"))
            cells.append("<tr>" + "".join(f"<td>{escape(value)}</td>" for value in values) + "</tr>")
        entries = "".join(f"<li><time>{escape(row['timestamp'])}</time> {escape(row['event'].replace('_', ' '))}</li>"
                          for row in reversed(history))
        heads = ("Agent", "Role", "Checkpoint version", "Coverage", "Drift", "Remediation")
        header = "".join(f"<th scope=\"col\">{title}</th>" for title in heads)
        version = escape(status["ground_truth"]["version"] if status["ground_truth"] else "No version published")
        return HTMLResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <meta http-equiv="refresh" content="15"><title>Agent context</title>
        <style>body{{font:1rem system-ui;margin:auto;padding:2rem;max-width:72rem;color:#172334}}
        table{{border-collapse:collapse;width:100%}}th,td{{padding:.65rem;text-align:left;border-bottom:1px solid #ccd5df}}
        .table{{overflow:auto}}time{{color:#496078}}li{{margin:.4rem 0}}</style></head><body>
        <nav><a href="/dashboard">Graph explorer</a> · <a href="/context/events">Event evidence</a></nav>
        <main><h1>Agent context</h1><p>Ground truth version <strong>{version}</strong></p>
        <div class="table"><table><thead><tr>{header}</tr></thead><tbody>{''.join(cells)}</tbody></table></div>
        <h2>Recent events</h2><ul>{entries}</ul></main></body></html>""")
