"""Export acceptance evidence without copying full payloads or provider content."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import xml.etree.ElementTree as ET


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def junit(path):
    tree = ET.parse(path)
    suites = list(tree.iter("testsuite"))
    cases = list(tree.iter("testcase"))
    outcomes = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0}
    issues = []
    for case in cases:
        marker = next((child for child in case if child.tag in ("failure", "error", "skipped")), None)
        if marker is None:
            outcomes["passed"] += 1
            continue
        group = {"failure": "failed", "error": "errors", "skipped": "skipped"}[marker.tag]
        outcomes[group] += 1
        issues.append({"test": f"{case.get('classname')}::{case.get('name')}", "result": group,
                       "reason": (marker.get("message") or "").splitlines()[0:1]})
    return {"total": len(cases), **outcomes,
            "duration_seconds": sum(float(suite.get("time", 0)) for suite in suites),
            "started_at": next((suite.get("timestamp") for suite in suites if suite.get("timestamp")), None),
            "sha256": digest(path), "issues": issues}


def live_demo(folder):
    path = folder / "report.json"
    result = json.loads(path.read_text(encoding="utf-8"))
    execution = result["agent_execution"]
    events = {}
    with sqlite3.connect((folder / "quads-events.sqlite").resolve().as_uri() + "?mode=ro", uri=True) as db:
        for event_id, kind, raw in db.execute("SELECT id,event,detail FROM context_events ORDER BY id"):
            detail = json.loads(raw)
            if kind.startswith("remediation_") and detail.get("agent") == execution["agent"]:
                events.setdefault(kind, []).append(event_id)
    return {"origin": "local-live-model-on-synthetic-committed-source", "baseline": result["baseline"],
            "version": result["manifest"], "execution": execution, "journal_event_ids": events,
            "agents": {key: {field: item[field] for field in ("assessment", "remediation")}
                       for key, item in result["agents"].items()},
            "artifact_sha256": {name: digest(folder / name) for name in execution.get("artifacts", [])},
            "report_sha256": digest(path)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--junit", nargs=2, action="append", default=[], metavar=("SCOPE", "PATH"))
    parser.add_argument("--demo", type=Path)
    parser.add_argument("--validation", type=Path)
    parser.add_argument("--research", type=Path, default=Path("evaluation/final-research/results.json"))
    args = parser.parse_args()
    result = {"schema_version": 1, "python": sys.version.split()[0],
              "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
              "dirty_worktree": bool(subprocess.check_output(["git", "status", "--porcelain"], text=True)),
              "research": {"path": args.research.as_posix(), "sha256": digest(args.research)},
              "test_runs": {scope: junit(Path(path)) for scope, path in args.junit}}
    if args.demo:
        result["live_agent_demo"] = live_demo(args.demo)
    if args.validation:
        raw = json.loads(args.validation.read_text(encoding="utf-8"))
        result["identification"] = {field: raw[field] for field in
            ("conforms", "total_assertions", "invalid_assertions", "missing_provenance", "shacl_violations") if field in raw}
        result["identification"]["report_sha256"] = digest(args.validation)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    pending = args.out.with_suffix(args.out.suffix + ".tmp")
    pending.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    pending.replace(args.out)


if __name__ == "__main__":
    main()
