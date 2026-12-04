"""Repeat the same public CUAD input with the provider cache disabled."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cuad", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20261204)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 2:
        parser.error("At least two independent calls are required")
    from os import environ

    environment = dict(environ)
    environment.pop("CONTEXTGRAPH_LLM_CACHE", None)
    rows = []
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="cuad-live-repeat-") as scratch:
        for index in range(args.repeats):
            target = Path(scratch) / f"{index}.json"
            command = [sys.executable, str(Path(__file__).with_name("evaluate_probabilistic_extraction.py")),
                       "--cuad", str(args.cuad), "--seed", str(args.seed), "--limit", "1",
                       "--batch-size", "1", "--out", str(target)]
            completed = subprocess.run(command, env=environment, check=False, timeout=900)
            run = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
            result = run.get("probabilistic", {})
            decision = [{"excerpt": row["n"], "confidence": row["p"]} for row in result.get("decisions", ())]
            rows.append({"run": index + 1, "source": run.get("cases", [{}])[0].get("source"),
                         "model": result.get("models"), "seconds": result.get("seconds"),
                         "failed": bool(completed.returncode), "decision": decision,
                         "sha256": sha256(json.dumps(decision, sort_keys=True).encode()).hexdigest()
                         if decision else None})
            valid = [row["sha256"] for row in rows if row["sha256"] and not row["failed"]]
            args.out.write_text(json.dumps({"requested": args.repeats, "seed": args.seed,
                                            "runs": rows, "successful": len(valid),
                                            "identical": len(set(valid)) == 1 if len(valid) >= 2 else None},
                                           indent=2) + "\n", encoding="utf-8")
    return int(len(valid) != args.repeats)


if __name__ == "__main__":
    raise SystemExit(main())
