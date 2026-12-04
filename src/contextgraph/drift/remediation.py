"""Remediation levels (§7.3 Step 7, PART4 Task 4.8).

EXACT CONTRACT.md §7 thresholds — do not tune:
  score = 0.0         -> CONTINUE
  0.0 < score < 0.35  -> REFRESH
  0.35 <= score < 0.60 -> RE-BRIEF
  0.60 <= score < 0.85 -> RE-PLAN
  score >= 0.85       -> ROLLBACK
"""

from __future__ import annotations

CONTINUE, REFRESH, RE_BRIEF, RE_PLAN, ROLLBACK = (
    "CONTINUE", "REFRESH", "RE-BRIEF", "RE-PLAN", "ROLLBACK")
RESTART = "RESTART"
REVISION2_ACTIONS = (CONTINUE, REFRESH, RE_BRIEF, RE_PLAN, ROLLBACK, RESTART)


def remediate(score: float) -> str:
    """Map a severity score to its remediation action (exact boundaries)."""
    score = float(score)
    if score == 0.0:
        return CONTINUE
    if 0.0 < score < 0.35:
        return REFRESH
    if 0.35 <= score < 0.60:
        return RE_BRIEF
    if 0.60 <= score < 0.85:
        return RE_PLAN
    return ROLLBACK


def revision2(categories, severity, *, assessment="affected", spec_change="unspecified",
              conflicting_code=False, targeted_fix_possible=True, conflicting_drifts=False):
    """Select the minimum viable action from the Revision 2 decision table."""
    if assessment == "unaffected":
        return CONTINUE
    if assessment == "indeterminate" and not categories:
        return RE_BRIEF
    if len(categories) > 1 and not targeted_fix_possible and (conflicting_drifts or conflicting_code):
        return RESTART
    rollback = bool({"Spec Drift", "Coordination Drift"}.intersection(categories) or (
        "Code Drift" in categories and severity == "HIGH"))
    if "Intent Drift" in categories or (conflicting_code and rollback):
        return ROLLBACK
    choices = []
    for category in categories:
        if category == "Spec Drift":
            choices.append(RE_BRIEF if spec_change == "additive" else RE_PLAN)
        elif category == "Coordination Drift":
            choices.append(RE_BRIEF)
        elif category == "Environment Drift":
            choices.append(REFRESH if severity == "LOW" else RE_PLAN if severity == "HIGH" else RE_BRIEF)
        elif category == "Code Drift":
            choices.append({"HIGH": RE_PLAN, "MEDIUM": RE_BRIEF, "LOW": REFRESH}.get(severity, CONTINUE))
    return max(choices, key=REVISION2_ACTIONS.index) if choices else RE_BRIEF
