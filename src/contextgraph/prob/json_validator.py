"""Validated LLM JSON output (PART2_PLAN Task 2.1, Algorithm 2).

Frozen extraction-output schema (OPEN_QUESTIONS Q13 contribution):
  top level: JSON array of claims, or {"claims": [...]}
  claim: {"subject": str, "predicate": str, "object": str,
          "confidence": number 0..1, "evidence": [str] (optional)}

Malformed responses are rejected with surfaced errors; valid claims are
returned as typed claim dicts. Nothing is silently dropped: every skipped
claim has a matching error entry.
"""

from __future__ import annotations

import json


def response_schema(located=False):
    """The wire contract used by live semantic extraction."""
    fields = {name: {"type": "string"} for name in ("subject", "predicate", "object")}
    fields["confidence"] = {"type": "number"}
    fields["evidence"] = {"type": "array", "items": {"type": "string"}}
    if located:
        fields["span_ids"] = {"type": "array", "items": {"type": "string"}}
    item = {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}
    return {"type": "object", "properties": {"claims": {"type": "array", "items": item}},
            "required": ["claims"], "additionalProperties": False}


def make_response(model: str, claims: list, errors: list) -> dict:
    return {"model": model, "claims": claims, "errors": errors}


def _claim_errors(item, index: int) -> list:
    errors = []
    if not isinstance(item, dict):
        return ["claim #%d: must be an object" % index]
    for field in ("subject", "predicate", "object"):
        value = item.get(field)
        if not isinstance(value, str) or not value.strip():
            errors.append("claim #%d: missing/empty %r" % (index, field))
    conf = item.get("confidence")
    if not (isinstance(conf, (int, float)) and not isinstance(conf, bool) and 0.0 <= conf <= 1.0):
        errors.append("claim #%d: confidence must be a number in [0, 1]" % index)
    if "evidence" in item:
        ev = item["evidence"]
        if not (isinstance(ev, list) and all(isinstance(x, str) for x in ev)):
            errors.append("claim #%d: evidence must be a list of strings" % index)
    return errors


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _invalid_constant(_):
    raise ValueError("non-JSON number")


def validate_response(text: str, model: str, *, allow_single=False, document=False, strict=False) -> dict:
    """Parse + validate raw LLM text into a typed LlmResponse dict."""
    try:
        if not isinstance(text, str):
            raise ValueError("non-text response")
        data = json.loads(text, object_pairs_hook=_unique_keys, parse_constant=_invalid_constant)
    except (ValueError, RecursionError):
        return make_response(model, [], ["response is not valid JSON with unique keys"])
    if strict and (not isinstance(data, dict) or set(data) != {"claims"}):
        return make_response(model, [], ["response must be an object containing only 'claims'"])
    if isinstance(data, dict):
        if "claims" in data:
            items = data["claims"]
        elif allow_single:
            items = [data]
        else:
            return make_response(model, [], ["response object must contain a 'claims' array"])
    elif isinstance(data, list):
        items = data
    else:
        return make_response(model, [], ["response must be a JSON array or {'claims': [...]}"])
    if not isinstance(items, list):
        return make_response(model, [], ["'claims' must be an array"])
    if len(items) > 128:
        return make_response(model, [], ["response exceeds 128 claims"])
    claims, errors = [], []
    required = set(response_schema(document)["properties"]["claims"]["items"]["required"]) if strict else set()
    for i, item in enumerate(items):
        item_errors = _claim_errors(item, i)
        if strict and isinstance(item, dict):
            if set(item) != required:
                item_errors.append(f"claim #{i}: missing or unexpected fields")
            strings = [item.get(key) for key in ("subject", "predicate", "object")]
            if any(isinstance(value, str) and len(value) > 2000 for value in strings):
                item_errors.append(f"claim #{i}: term exceeds length limit")
            for key, maximum in (("evidence", 2000), ("span_ids", 80)):
                if key in required:
                    values = item.get(key)
                    if not (isinstance(values, list) and 1 <= len(values) <= 12
                            and all(isinstance(value, str) and value.strip() and len(value) <= maximum
                                    for value in values)):
                        item_errors.append(f"claim #{i}: invalid {key}")
        if document and isinstance(item, dict):
            spans = item.get("span_ids", [])
            if not isinstance(spans, list) or not all(isinstance(span, str) and span.strip() for span in spans):
                item_errors.append(f"claim #{i}: span_ids must be a list of non-empty strings")
            if item.get("supportType") not in (None, "DIRECT", "INDIRECT", "SYNTHETIC", "UNRESOLVED"):
                item_errors.append(f"claim #{i}: unsupported support type")
        if item_errors:
            errors.extend(item_errors)
            continue
        claims.append(
            {
                "subject": item["subject"].strip(),
                "predicate": item["predicate"].strip(),
                "object": item["object"].strip(),
                "confidence": float(item["confidence"]),
                "evidence": list(item.get("evidence") or []),
            }
        )
        if document:
            claims[-1].update(span_ids=item.get("span_ids", []), model_support=item.get("supportType"))
    return make_response(model, [] if strict and errors else claims, errors)
