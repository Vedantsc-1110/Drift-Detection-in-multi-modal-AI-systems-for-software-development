"""Turtle serializer: fact dicts -> three plain-Turtle files (PART1_PLAN Task 1.7).

Outputs (CONTRACT.md §6): ofbiz_structural.ttl, airflow.ttl, cicd.ttl.
Each file is a PLAIN Turtle dataset with NO GRAPH blocks (Parts 3/4 wrap
files into Named Graphs at load time).
"""

from __future__ import annotations

from functools import lru_cache
from hashlib import file_digest
from itertools import islice
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, sleep

from pyoxigraph import NamedNode, RdfFormat, Store
from rdflib.namespace import RDF

from .assertions import AssertionCapture
from .contract_store import GRAPH_FILES, _node
from .triple_builder import route_filename, write_graph

OUTPUT_FILES = ("ofbiz_structural.ttl", "airflow.ttl", "cicd.ttl")
DEFAULT_BULK_CHUNK_SIZE = 500_000
_RETRY_DELAYS = (0, 0.05, 0.2, 0.5, 1.0)


def publish_file(staged, target):
    for attempt, delay in enumerate(_RETRY_DELAYS):
        if delay:
            sleep(delay)
        try:
            os.replace(staged, target)
            return
        except OSError as exc:
            if getattr(exc, "winerror", None) not in {5, 32, 33} or attempt == len(_RETRY_DELAYS) - 1:
                raise


def _temporary_store(staging):
    for attempt, delay in enumerate(_RETRY_DELAYS):
        if delay:
            sleep(delay)
        try:
            return Store(staging / f"quads-{attempt}")
        except OSError as exc:
            if os.name != "nt" or "Failed to rename" not in str(exc) or attempt == len(_RETRY_DELAYS) - 1:
                raise


class _TripleWriter(AssertionCapture):
    def __init__(self, stream, batch_size):
        self.stream = stream
        self.batch_size = batch_size
        self.terms = lru_cache(maxsize=8192)(lambda term: str(_node(term)))
        self.observations = set()
        self.pending = []
        self.serialization_seconds = 0.0
        self.statement_type = (RDF.type, RDF.Statement)

    def add(self, triple):
        self.capture(triple)
        subject, predicate, value = triple
        if (predicate, value) == self.statement_type:
            self.observations.add(subject)
        term = self.terms
        self.pending.append(f"{term(subject)} {term(predicate)} {term(value)} .\n")
        if len(self.pending) >= self.batch_size:
            self.flush()

    def __contains__(self, triple):
        # The shared emitter only tests whether an assertion has already been written.
        return triple[1:] == self.statement_type and triple[0] in self.observations

    def flush(self):
        if self.pending:
            started = perf_counter()
            self.stream.write("".join(self.pending).encode("utf-8"))
            self.serialization_seconds += perf_counter() - started
            self.pending.clear()


def _load_triples(store, spool, graph_name, chunk_size):
    if not chunk_size:
        store.bulk_load(path=spool, format=RdfFormat.N_TRIPLES, to_graph=graph_name)
        return
    with spool.open("rb") as stream:
        while chunk := b"".join(islice(stream, chunk_size)):
            store.bulk_load(input=chunk, format=RdfFormat.N_TRIPLES, to_graph=graph_name)


def serialize(facts: list, repo_root, out_dir, generated_at: str = "", *,
              batch_size=16000, bulk_chunk_size=DEFAULT_BULK_CHUNK_SIZE, manifest_hashes=None) -> dict:
    """Stage Turtle as N-Triples and count distinct RDF in isolated named graphs."""
    if batch_size < 1 or bulk_chunk_size < 0:
        raise ValueError("batch_size must be positive and bulk_chunk_size must be nonnegative")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    buckets: dict[str, list] = {name: [] for name in OUTPUT_FILES}
    for fact in facts:
        buckets[route_filename(fact)].append(fact)
    result = {}
    graph_names = {filename: NamedNode(name) for name, filename in GRAPH_FILES.items()}
    with TemporaryDirectory(prefix=".rdf-build-", dir=out_dir) as temporary:
        staging = Path(temporary)
        store = _temporary_store(staging)
        try:
            previous = 0
            for name, bucket in buckets.items():
                graph_name = graph_names[name]
                spool = staging / name
                started = perf_counter()
                with spool.open("wb") as stream:
                    writer = _TripleWriter(stream, batch_size)
                    write_graph(writer, bucket, repo_root, generated_at, manifest_hashes=manifest_hashes)
                    writer.flush()
                generation = perf_counter() - started - writer.serialization_seconds
                started = perf_counter()
                if bucket:
                    _load_triples(store, spool, graph_name, bulk_chunk_size)
                    count = len(store)
                else:
                    count = previous
                insertion = perf_counter() - started
                started = perf_counter()
                with spool.open("r+b") as stream:
                    os.fsync(stream.fileno())
                    digest = file_digest(stream, "sha256").hexdigest()
                result[name] = {"path": str(out_dir / name), "facts": len(bucket),
                                "triples": count - previous, "generation_seconds": generation,
                                "insertion_seconds": insertion,
                                "serialization_seconds": writer.serialization_seconds + perf_counter() - started,
                                "sha256": digest}
                previous = count
        finally:
            store = None
        for name in OUTPUT_FILES:
            publish_file(staging / name, out_dir / name)
    return result
