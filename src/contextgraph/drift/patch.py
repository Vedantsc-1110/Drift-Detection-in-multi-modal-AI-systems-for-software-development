"""Context patches (§7.3 Step 8, PART4 Task 4.8).

Per affected agent: diff summary with specific triples, invalidated
assumptions, recommended remediation with evidence, and the new context
snapshot. Pure data assembly — deterministic, no I/O.
"""

from __future__ import annotations

import hashlib
import json

NEXT_STEPS = {
    "CONTINUE": "Continue the current task using the existing checkpoint.",
    "REFRESH": "Refresh the affected context metadata and acknowledge the patch.",
    "RE-BRIEF": "Review the changed context, then acknowledge before resuming.",
    "RE-PLAN": "Revise the affected plan, then acknowledge the new context.",
    "ROLLBACK": "Review and resolve conflicting work externally, then confirm resolution before resuming.",
    "RESTART": "Review why targeted correction is impossible, confirm an external restart, and load the new checkpoint.",
}


def build_patch(agent: str, diff: dict, severity: dict, remediation: str,
                snapshot_triples: list) -> dict:
    """Assemble the four documented patch sections."""
    invalidated = []
    for triple in diff.get("removals", []) + [m[:3] for m in diff.get("modifications", [])]:
        invalidated.append("assumed present, now changed: %s %s %s" % tuple(triple))
    evidence = sorted({triple[2] for triple in diff.get("additions", [])}
                      | {triple[2] for triple in diff.get("removals", [])})
    return {
        "agent": agent,
        "diff_summary": {kind: list(diff.get(kind, [])) for kind in ("additions", "removals", "modifications")},
        "invalidated_assumptions": sorted(invalidated),
        "remediation": {"action": remediation, "severity": severity.get("score"),
                        "evidence": evidence},
        "snapshot": {"agent": agent, "triples": sorted(snapshot_triples)},
    }


def agent_patch(agent_id, categories, action, changes, assumptions, version, *, findings,
                checkpoint=None, severity=None, dependencies=None, truth_graph=None, trigger=None):
    """Prepare a Revision 2 patch from evidence. Agent application is explicit."""
    deletion = [row["n3"] for row in changes["removals"]]
    insertion = [row["n3"] for row in changes["additions"]]
    for row in changes["modifications"]:
        deletion.append(row["old"]["n3"])
        insertion.append(row["new"]["n3"])
    patch = {
        "agent_id": agent_id, "drift_type": categories, "context_version": version,
        "remediation_level": action, "summary": " ".join(finding["message"] for finding in findings),
        "invalidated_assumptions": assumptions,
        "graph_updates": {"deletions": sorted(set(deletion)), "insertions": sorted(set(insertion))},
        "recommended_action": action,
        "review_required": "Intent Drift" in categories or action == "RESTART",
        "previous_context_version": checkpoint["version"] if checkpoint else None,
        "new_context_version": version, "from_checkpoint": checkpoint["graph"] if checkpoint else None,
        "context_graphs": {"previous": "urn:truth-version:" + checkpoint["version"] if checkpoint else None,
                           "new": truth_graph},
        "changed_facts": changes["modifications"], "added_facts": changes["additions"],
        "removed_facts": changes["removals"], "changed_dependencies": dependencies or [],
        "impact_explanation": findings, "severity": severity,
        "evidence": {"trigger": trigger or {}, "findings": findings},
        "required_next_step": NEXT_STEPS[action], "execution_mode": "dry-run",
    }
    identity = (agent_id, patch["from_checkpoint"], version, action, categories, patch["graph_updates"],
                sorted({item["assumption"] for item in assumptions}))
    patch["patch_id"] = "urn:context-patch:" + hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    return patch
