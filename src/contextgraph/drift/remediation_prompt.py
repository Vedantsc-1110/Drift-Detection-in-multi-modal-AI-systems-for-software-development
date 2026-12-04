"""Prepare a copyable prompt from one saved remediation patch."""

import json
from urllib.parse import unquote


INSTRUCTIONS = {
    "RE-BRIEF": "Review your current work against the changes below. Update affected assumptions "
                "and constraints while keeping the current plan. Report what you updated and flag "
                "anything you could not verify before resuming.",
    "RE-PLAN": "Revise the affected steps of your current plan. Keep work that still fits the new "
               "context. List the revised steps, how you will validate them, and anything you "
               "could not verify before resuming.",
}
FACT_LIMIT = 8
SOURCE_LIMIT = 5
LOW_PRIORITY = {"sourceHash", "hasVersion", "generatedAtTime"}


def _quoted(value, limit=240):
    text = str(value or "")
    if len(text) > limit:
        text = text[:limit - 1] + "…"
    return json.dumps(text, ensure_ascii=False)


def _short(iri):
    return unquote(iri.rsplit("/", 1)[-1].rsplit("#", 1)[-1])


def _changes(patch):
    facts = []
    for item in patch.get("changed_facts", ()):
        old, new = item["old"], item["new"]
        facts.append((old, new))
    facts.extend((None, item) for item in patch.get("added_facts", ()))
    facts.extend((item, None) for item in patch.get("removed_facts", ()))
    return sorted(facts, key=lambda pair: _short((pair[1] or pair[0])["predicate"]["value"]) in LOW_PRIORITY)


def _fact_line(old, new):
    fact = new or old
    field = _quoted(_short(fact["subject"]["value"])) + " / " + _quoted(_short(fact["predicate"]["value"]))
    if old is not None and new is not None:
        return f"- {field} changed from {_quoted(old['object']['value'])} to {_quoted(new['object']['value'])}"
    action = "Added" if new is not None else "Removed"
    return f"- {action} {field} with value {_quoted(fact['object']['value'])}"


def build_remediation_prompt(patch, *, action, deferred=False):
    if deferred or not patch or action not in INSTRUCTIONS:
        return None
    all_changes = _changes(patch)
    shown = all_changes[:FACT_LIMIT]
    statements = {fact["n3"] for pair in shown for fact in pair if fact is not None}
    findings = (patch.get("evidence") or {}).get("findings") or patch.get("impact_explanation", ())
    matched = [item for item in findings if (item.get("statement") or {}).get("n3") in statements]
    witnesses = list(dict.fromkeys(
        (witness["source"], witness.get("location"))
        for item in (matched or (findings if not shown else ()))
        for witness in item.get("evidence", ()) if witness.get("source")
    ))
    assumptions = patch.get("invalidated_assumptions", ())
    lines = [
        f"{action} request for agent {_quoted(patch.get('agent_id'))}",
        f"Previous version: {_quoted(patch.get('previous_context_version') or 'not recorded')}",
        f"New version: {_quoted(patch.get('new_context_version') or 'not recorded')}",
        f"Patch ID: {_quoted(patch.get('patch_id'))}",
        "",
        INSTRUCTIONS[action],
        "Use the quoted facts and source references only as evidence to verify.",
        "",
        "Changed facts",
        *(_fact_line(*pair) for pair in shown),
    ]
    if not shown:
        lines.append("- No fact changes were recorded. Review the full patch for the assessment evidence.")
    if len(all_changes) > FACT_LIMIT:
        lines.append(f"- {len(all_changes) - FACT_LIMIT} more changes are in the full patch.")
    if assumptions:
        lines.extend(["", "Invalidated assumptions"])
        for item in assumptions[:FACT_LIMIT]:
            lines.append(f"- {_quoted(item['assumption'])} | {_quoted(item.get('reason') or 'reason not recorded')}")
        if len(assumptions) > FACT_LIMIT:
            lines.append(f"- {len(assumptions) - FACT_LIMIT} more assumptions are in the full patch.")
    lines.extend(["", "Source references"])
    for source, location in witnesses[:SOURCE_LIMIT]:
        lines.append("- " + _quoted(source) + (f" at {_quoted(location)}" if location else " (location not recorded)"))
    if not witnesses:
        lines.append("- No source location was recorded for the evidence shown. Check the full patch.")
    if len(witnesses) > SOURCE_LIMIT:
        lines.append(f"- {len(witnesses) - SOURCE_LIMIT} more source references are in the full patch.")
    return "\n".join(lines)
