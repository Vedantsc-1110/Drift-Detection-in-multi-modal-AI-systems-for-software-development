"""Propose flow: deterministic input -> model -> validated ProbabilisticFacts."""
from __future__ import annotations

import datetime

from . import prompts
from .corroboration import corroborate
from .json_validator import validate_response
from .router import extract_response
from .schema import EXTRACTION_TYPE


def collect_example_services(facts, source_file: str):
    """Small controlled input: services + explicit params from one source file."""
    services = {}
    for fact in facts:
        prov = fact.get("prov", {})
        if prov.get("file") != source_file:
            continue
        if fact["kind"] == "service":
            services[fact["props"]["name"]] = {
                "uri": fact["id"],
                "name": fact["props"]["name"],
                "engine": fact["props"].get("engine", ""),
                "description": fact["props"].get("description", ""),
                "params": [],
            }
        elif fact["kind"] == "service_param" and "via" not in fact["id"]:
            for svc in services.values():
                if fact["id"].startswith(svc["uri"] + "/param/"):
                    svc["params"].append(
                        {"name": fact["props"]["name"], "type": fact["props"].get("type", ""),
                         "mode": fact["props"].get("mode", "")}
                    )
    return sorted(services.values(), key=lambda s: s["name"])


def _utcnow():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _sidecar_validation(raw, model):
    result = validate_response(raw, model, allow_single=True)
    allowed = []
    for claim in result["claims"]:
        if claim["predicate"] not in prompts.ALLOWED_PREDICATES:
            result["errors"].append("claim predicate outside controlled vocabulary")
        elif not claim["evidence"] or not all(item.strip() for item in claim["evidence"]):
            result["errors"].append("claim lacks source evidence")
        else:
            allowed.append(claim)
    result["claims"] = allowed
    return result


def propose_result(client, services, model_name="", now=None, *, deterministic=None):
    """Use shared routing and scoring, retaining the sidecar review fields."""
    response = extract_response(client, prompts.SYSTEM, prompts.build_user_prompt(services),
                                validator=_sidecar_validation, fallback_name=model_name)
    metadata = {key: response[key] for key in ("model", "provider", "model_id")}
    now = now or _utcnow()
    claims = [{**claim, **metadata} for claim in response["claims"]]
    facts = [
        {**claim, "promptVersion": prompts.PROMPT_VERSION, "extractionType": EXTRACTION_TYPE,
         "status": "proposed", "extractedAt": now}
        for claim in corroborate(claims, deterministic)
    ]
    return facts, response


def propose(client, services, model_name="", now=None, *, deterministic=None):
    """Original public return shape, (proposals, errors)."""
    facts, response = propose_result(client, services, model_name, now, deterministic=deterministic)
    return facts, response["errors"]
