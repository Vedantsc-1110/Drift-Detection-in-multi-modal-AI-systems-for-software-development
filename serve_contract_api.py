"""Serve the local explorer and monitoring dashboard.

Run ``python serve_contract_api.py --demo`` for the labeled fixture demo, or
``python serve_contract_api.py --data outputs/my-run`` for extracted Turtle.
Use ``--context-store`` to open persisted checkpoints and events.
"""
import argparse
import asyncio
import sys
from contextlib import asynccontextmanager
from tempfile import TemporaryDirectory
from pathlib import Path

import uvicorn
from starlette.middleware.trustedhost import TrustedHostMiddleware

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from contextgraph.contract_api import create_app
from contextgraph.contract_store import ContractStore, GRAPH_FILES
from contextgraph.project_import import DEFAULT_IMPORT_LIMITS, ImportLimits, ProjectImports, attach_imports

LOADS = (("structural.ttl", "urn:ofbiz_structural"), ("airflow.ttl", "urn:airflow"),
         ("semantic.ttl", "urn:ofbiz_semantic"), ("cuad.ttl", "urn:cuad"),
         ("bridges.ttl", "urn:bridges"))


def load_data(store: ContractStore, directory: Path, *, bulk=False) -> dict[str, int]:
    """Load canonical output names, with aliases for the original API fixtures."""
    if not directory.is_dir():
        raise ValueError(f"Data directory does not exist: {directory}")
    aliases = {graph: filename for filename, graph in LOADS}
    files = {**GRAPH_FILES, "urn:bridges": "bridges.ttl"}
    loader = store.load_initial_file if bulk else store.load_file
    loaded = {}
    for graph, filename in files.items():
        path = directory / filename
        if not path.is_file():
            path = directory / aliases.get(graph, filename)
        if path.is_file():
            loaded[graph] = loader(path, graph)
    if not loaded:
        raise ValueError("No recognized Turtle files found. Use --demo or a contract pipeline output directory.")
    return loaded


def serve(app, port, *, projects_dir, query_timeout, import_limits):
    imports = ProjectImports(projects_dir, create_app, query_timeout=query_timeout, limits=import_limits)
    attach_imports(app, imports)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    try:
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    finally:
        imports.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--data", type=Path, help="Directory containing contract .ttl outputs")
    source.add_argument("--demo", action="store_true", help="Load curated API test fixtures")
    source.add_argument("--empty", action="store_true", help="Start with an empty workspace for GitHub imports")
    source.add_argument("--context-store", type=Path, help="Open an initialized agent-context Oxigraph store")
    parser.add_argument("--intent-shapes", type=Path, help="Optional SHACL shapes for proposed agent code")
    parser.add_argument("--orchestrate-repo", type=Path, help="Git repository to assess in the server process")
    parser.add_argument("--orchestrate-state", type=Path, help="Orchestration journal directory")
    parser.add_argument("--orchestrate-seed", help="Tracked Turtle seed used by the orchestrator")
    parser.add_argument("--orchestrate-documents", help="Repository-relative directory of tracked enterprise documents")
    parser.add_argument("--orchestrate-semantic-documents", action="store_true",
                        help="Run local LLM extraction on tracked documents")
    parser.add_argument("--orchestrate-partitions", help="Repository-relative directory of tracked canonical Turtle")
    parser.add_argument("--orchestrate-shapes", type=Path, help="Project SHACL constraints on candidate publication")
    parser.add_argument("--monitor-interval", type=float, help="Poll the configured repository every N seconds")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--source-root", type=Path,
                        help="Allow bounded working-copy previews within this source directory")
    parser.add_argument("--demo-context", action="store_true",
                        help="Label a versioned store as generated demonstration data")
    parser.add_argument("--query-timeout", type=float, default=5.0,
                        help="Read-only SPARQL deadline in seconds, at most 120 (default: 5)")
    parser.add_argument("--projects-dir", type=Path, default=Path(".tools/project-imports"),
                        help="Local storage for GitHub imports (default: .tools/project-imports)")
    parser.add_argument("--import-max-files", type=int, default=DEFAULT_IMPORT_LIMITS.max_files,
                        help="Maximum Git tree entries per GitHub import (default: %(default)s)")
    parser.add_argument("--import-max-total-mib", type=int, default=DEFAULT_IMPORT_LIMITS.max_total_mib,
                        help="Maximum combined tracked file size per GitHub import in MiB (default: %(default)s)")
    parser.add_argument("--import-max-file-mib", type=int, default=DEFAULT_IMPORT_LIMITS.max_file_mib,
                        help="Maximum size of a single file in MiB (default: %(default)s)")
    args = parser.parse_args()
    try:
        import_limits = ImportLimits(args.import_max_files, args.import_max_total_mib, args.import_max_file_mib)
    except ValueError as exc:
        parser.error(str(exc))
    if args.source_root is not None and not args.source_root.is_dir():
        parser.error("--source-root must be an existing directory")
    if args.demo_context and not args.context_store:
        parser.error("--demo-context requires --context-store")
    if not 0 < args.query_timeout <= 120:
        parser.error("--query-timeout must be greater than zero and at most 120 seconds")
    if bool(args.orchestrate_repo) != bool(args.orchestrate_state) or (
        args.orchestrate_repo and not args.context_store
    ):
        parser.error("orchestration requires --context-store, --orchestrate-repo and --orchestrate-state")
    if not args.orchestrate_repo and any((args.orchestrate_seed, args.orchestrate_documents,
                                         args.orchestrate_partitions, args.orchestrate_shapes,
                                         args.orchestrate_semantic_documents)):
        parser.error("orchestration source options require --orchestrate-repo")
    if args.monitor_interval is not None and (not args.orchestrate_repo or args.monitor_interval <= 0):
        parser.error("--monitor-interval requires orchestration and a positive interval")
    if args.context_store:
        from rdflib import Graph
        from contextgraph.drift.orchestration import CandidateRejected, Orchestrator
        from contextgraph.drift.registry import ContextRegistry

        store = ContractStore(args.context_store)
        try:
            registry = ContextRegistry(store)
            shapes = Graph().parse(args.intent_shapes, format="turtle") if args.intent_shapes else None
            publication_shapes = (Graph().parse(args.orchestrate_shapes, format="turtle")
                                  if args.orchestrate_shapes else None)
            engine = (Orchestrator(registry, args.orchestrate_repo, args.orchestrate_state,
                                   seed_path=args.orchestrate_seed, shapes=publication_shapes,
                                   documents_dir=args.orchestrate_documents, partitions_dir=args.orchestrate_partitions,
                                   semantic_documents=args.orchestrate_semantic_documents)
                      if args.orchestrate_repo else None)

            @asynccontextmanager
            async def lifecycle(_):
                stop = asyncio.Event()

                async def poll():
                    previous = None
                    while not stop.is_set():
                        try:
                            if engine.repo.head.is_valid():
                                head = engine.repo.head.commit.hexsha
                                if head != previous:
                                    try:
                                        await asyncio.to_thread(engine.run, head, trigger="monitor")
                                    except CandidateRejected:
                                        pass  # Already persisted by the orchestrator.
                                    previous = head
                        except Exception as exc:
                            print(f"Repository monitor: {exc}", file=sys.stderr)
                        try:
                            await asyncio.wait_for(stop.wait(), timeout=args.monitor_interval)
                        except TimeoutError:
                            continue

                task = asyncio.create_task(poll()) if args.monitor_interval else None
                try:
                    yield
                finally:
                    if task:
                        stop.set()
                        await task

            print(f"Open http://127.0.0.1:{args.port}/command-center")
            serve(create_app(store, data_info={"mode": "demo"} if args.demo_context else None,
                             context_registry=registry, intent_shapes=shapes,
                             orchestrator=engine, lifespan=lifecycle, query_timeout=args.query_timeout,
                             source_root=args.source_root), args.port,
                  projects_dir=args.projects_dir, query_timeout=args.query_timeout, import_limits=import_limits)
        finally:
            store.close()
        return

    data = (Path(__file__).resolve().parent / "tests/fixtures/contract/api" if args.demo else
            args.data.resolve() if args.data else None)
    fixture_root = Path(__file__).resolve().parent / "tests/fixtures"
    mode = "demo" if data and data.is_relative_to(fixture_root) else "local"
    with TemporaryDirectory(prefix="context-atlas-") as directory:
        store = ContractStore(Path(directory) / "quads")
        try:
            loaded = load_data(store, data, bulk=True) if data else {}
            print(f"Loaded {store.count()} triples across {len(loaded)} graphs ({mode}).")
            print(f"Open http://127.0.0.1:{args.port}/command-center")
            serve(create_app(store, data_info={"mode": mode, "source": str(data) if data else "Empty workspace"},
                             query_timeout=args.query_timeout, source_root=args.source_root), args.port,
                  projects_dir=args.projects_dir, query_timeout=args.query_timeout, import_limits=import_limits)
        except (ValueError, SyntaxError) as exc:
            parser.error(str(exc))
        finally:
            store.close()


if __name__ == "__main__":
    main()
