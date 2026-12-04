"""Run Git-to-context orchestration from a manual trigger, hook, or polling monitor."""

from __future__ import annotations

import argparse
import json
import shlex
import sys
import time
from pathlib import Path

from git import Repo
from rdflib import Graph

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from contextgraph.contract_store import ContractStore
from contextgraph.drift.event_log import ContextEventLog
from contextgraph.drift.orchestration import CandidateRejected, Orchestrator
from contextgraph.drift.registry import ContextRegistry


def _options(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--seed", help="Repository-relative tracked Turtle seed")
    parser.add_argument("--documents-dir", help="Track explicit EARS facts under this repository-relative directory")
    parser.add_argument("--semantic-documents", action="store_true", help="Run local LLM extraction on tracked documents.")
    parser.add_argument("--partitions-dir", help="Track canonical Turtle files in this repository-relative directory")
    parser.add_argument("--shapes", type=Path, help="SHACL constraints on candidate ground truth")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("--revision", default="HEAD")
    run.add_argument("--trigger", choices=("manual", "hook", "monitor"), default="manual")
    run.add_argument("--labels", type=Path)
    run.add_argument("--intent-shapes", type=Path)
    run.add_argument("--proposed", metavar="AGENT=PATH", action="append", default=[])
    run.add_argument("--summary", action="store_true", help="Print only the commit, version and status.")
    monitor = commands.add_parser("monitor")
    monitor.add_argument("--interval", type=float, default=3)
    monitor.add_argument("--watch-files", action="store_true")
    commands.add_parser("install-hook")
    for name in ("acknowledge", "status"):
        handle = commands.add_parser(name)
        handle.add_argument("patch_id")
    commands.choices["acknowledge"].add_argument("--external-resolution", action="store_true")
    commands.add_parser("manifest").add_argument("revision", nargs="?", default="HEAD")
    return parser.parse_args(argv)


def _install(args):
    repo = Repo(args.repo)
    target = Path(repo.git.rev_parse("--git-path", "hooks/post-commit"))
    if not target.is_absolute():
        target = Path(repo.working_tree_dir) / target
    argv = [sys.executable, str(Path(__file__).resolve()), "--repo", str(args.repo.resolve()),
            "--store", str(args.store.resolve()), "--state", str(args.state.resolve())]
    if args.seed:
        argv += ["--seed", args.seed]
    if args.semantic_documents:
        argv.append("--semantic-documents")
    for option, value in (("--documents-dir", args.documents_dir), ("--partitions-dir", args.partitions_dir)):
        if value:
            argv += [option, value]
    if args.shapes:
        argv += ["--shapes", str(args.shapes.resolve())]
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8") as stream:
        stream.write("#!/bin/sh\nexec " + shlex.join([*argv, "run", "--trigger", "hook", "--summary"]) + "\n")
    target.chmod(0o755)
    return {"hook": str(target)}


def _make_engine(store, args):
    shapes = Graph().parse(args.shapes, format="turtle") if args.shapes else None
    return Orchestrator(ContextRegistry(store), args.repo, args.state, seed_path=args.seed, shapes=shapes,
                        documents_dir=args.documents_dir, partitions_dir=args.partitions_dir,
                        semantic_documents=args.semantic_documents)


def _monitor(args):
    if args.interval <= 0:
        raise ValueError("monitor interval must be positive")
    repo = Repo(args.repo)
    args.store.parent.mkdir(parents=True, exist_ok=True)
    events = ContextEventLog(args.store.with_name(args.store.name + "-events.sqlite"))
    observed, handled = "", None
    while True:
        if args.watch_files:
            snapshot = repo.git.status("--porcelain", "-z")
            if snapshot != observed:
                events.log("worktree_observed", {"entries": snapshot.count("\x00"),
                                                  "publication": "awaiting committed sources"})
                observed = snapshot
        if not repo.head.is_valid():
            time.sleep(args.interval)
            continue
        commit = repo.head.commit.hexsha
        if commit != handled:
            store = None
            try:
                store = ContractStore(args.store)
                engine = _make_engine(store, args)
                report = engine.run(commit, trigger="monitor")
                print(json.dumps({key: report[key] for key in ("commit_sha", "version_id", "status")}), flush=True)
                handled = commit
            except CandidateRejected as exc:
                print(f"{commit}: {exc}", file=sys.stderr, flush=True)
                handled = commit
            except Exception as exc:
                print(f"{commit}: {exc}", file=sys.stderr, flush=True)
            finally:
                if store is not None:
                    store.close()
        time.sleep(args.interval)


def main(argv=None):
    args = _options(argv)
    if args.command == "install-hook":
        try:
            print(json.dumps(_install(args)))
            return 0
        except (OSError, ValueError) as exc:
            print(f"install-hook: {exc}", file=sys.stderr)
            return 1
    store = None
    try:
        if args.command == "monitor":
            return _monitor(args)
        store = ContractStore(args.store)
        engine = _make_engine(store, args)
        if args.command == "run":
            proposed = {}
            for option in args.proposed:
                agent, sep, path = option.partition("=")
                if not sep:
                    raise ValueError("--proposed requires AGENT=PATH")
                proposed[agent] = Graph().parse(path, format="turtle")
            result = engine.run(args.revision, trigger=args.trigger, proposed=proposed,
                                labels=json.loads(args.labels.read_text()) if args.labels else None,
                                intent_shapes=Graph().parse(args.intent_shapes, format="turtle")
                                if args.intent_shapes else None)
            if args.summary:
                result = {key: result[key] for key in ("commit_sha", "version_id", "status")}
        elif args.command == "acknowledge":
            result = engine.acknowledge(args.patch_id, external_resolution=args.external_resolution)
        elif args.command == "status":
            result = engine.notification_status(args.patch_id)
        else:
            result = engine.journal.get(engine.repo.commit(args.revision).hexsha)
            if result is None:
                raise ValueError("commit has no orchestration manifest")
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        print(f"{args.command}: {exc}", file=sys.stderr)
        return 1
    finally:
        if store is not None:
            store.close()
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
