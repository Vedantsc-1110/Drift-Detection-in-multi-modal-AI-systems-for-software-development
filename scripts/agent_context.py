"""Manage the Revision 2 context registry and assess stored agent checkpoints."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from rdflib import Graph
from rdflib.namespace import RDF

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from contextgraph.contract_store import ContractStore
from contextgraph.assertions import CTX, statement_of
from contextgraph.drift.drift_pipeline import run_agents
from contextgraph.drift.registry import ContextRegistry
from contextgraph.normalization import read_partitions


def _json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _graph(path):
    return Graph().parse(path, format="turtle")


def _proposals(values):
    result = {}
    for value in values:
        agent, separator, path = value.partition("=")
        if not separator:
            raise ValueError("proposed graphs use AGENT=PATH")
        result[agent] = _graph(path)
    return result


def _workspaces(values):
    result = {}
    for value in values:
        agent, separator, path = value.partition("=")
        if not separator:
            raise ValueError("workspaces use AGENT=PATH")
        result[agent] = Path(path)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    publish = commands.add_parser("publish")
    publish.add_argument("version")
    publish.add_argument("graph", type=Path)
    publish.add_argument("--sources", type=Path, help="Merge canonical source partitions into the authored truth.")
    project = commands.add_parser("project")
    project.add_argument("id")
    project.add_argument("name")
    for command in ("agent", "specification", "acknowledge"):
        handle = commands.add_parser(command)
        handle.add_argument("record", type=Path)
    spec = commands.add_parser("spec")
    spec.add_argument("id")
    spec.add_argument("--version", type=int)
    spec.add_argument("--out", type=Path)
    commands.choices["acknowledge"].add_argument("--external-resolution", action="store_true")
    checkpoint = commands.add_parser("checkpoint")
    checkpoint.add_argument("id")
    checkpoint.add_argument("--graph", type=Path)
    checkpoint.add_argument("--version")
    checkpoint.add_argument("--incomplete", action="store_true")
    snapshot = commands.add_parser("snapshot")
    snapshot.add_argument("graph")
    snapshot.add_argument("--out", type=Path)
    assess = commands.add_parser("assess")
    assess.add_argument("--shapes", type=Path)
    assess.add_argument("--labels", type=Path)
    assess.add_argument("--proposed", action="append", default=[], metavar="AGENT=PATH")
    assess.add_argument("--workspace", action="append", default=[], metavar="AGENT=PATH")
    assess.add_argument("--git-root", type=Path)
    assess.add_argument("--since")
    assess.add_argument("--out", type=Path)
    commands.add_parser("status")
    commands.add_parser("events")
    args = parser.parse_args(argv)
    store = ContractStore(args.store)
    try:
        registry = ContextRegistry(store)
        cmd = args.command
        if cmd == "publish":
            graph = _graph(args.graph)
            if args.sources:
                for name, part in read_partitions(args.sources).items():
                    if name == "urn:bridges" and any(statement_of(part, node) in part for node in
                                                     part.subjects(RDF.type, CTX.BridgeCandidate)):
                        raise ValueError("source bridges contain a materialized lexical candidate")
                    graph += part
            result = registry.publish_ground_truth(graph, args.version)
        elif cmd == "project":
            result = {"project": registry.register_project(args.id, args.name)}
        elif cmd == "agent":
            result = registry.register_agent(**_json(args.record))
        elif cmd == "specification":
            result = {"specification": registry.register_specification(**_json(args.record))}
        elif cmd == "spec":
            spec = registry.specification(args.id, args.version)
            result = {"specification": str(spec.identifier)}
            if args.out:
                spec.serialize(args.out, format="turtle")
            else:
                result["turtle"] = spec.serialize(format="turtle")
        elif cmd == "checkpoint":
            result = registry.checkpoint(args.id, graph=_graph(args.graph) if args.graph else None,
                                         complete=not args.incomplete, context_version=args.version)
        elif cmd == "snapshot":
            result = registry.snapshot_info(args.graph)
            if args.out:
                registry.graph(args.graph).serialize(args.out, format="turtle")
        elif cmd == "acknowledge":
            result = registry.acknowledge(_json(args.record), external_resolution=args.external_resolution)
        elif cmd == "assess":
            result = run_agents(registry, labels=_json(args.labels) if args.labels else None,
                                proposed=_proposals(args.proposed), shapes=_graph(args.shapes) if args.shapes else None,
                                workspaces=_workspaces(args.workspace), repo_path=args.git_root, since_sha=args.since)
            if args.out:
                args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                result = {"report": str(args.out), "event_id": result["event_id"]}
        elif cmd == "events":
            result = registry.events.rows()
        else:
            result = {"ground_truth": registry.latest(),
                      "agents": [registry.agent(key) for key in registry.agents()]}
    except (KeyError, TypeError, ValueError, RuntimeError, OSError, SyntaxError) as exc:
        print(f"{args.command}: {exc}", file=sys.stderr)
        return 1
    finally:
        store.close()
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
