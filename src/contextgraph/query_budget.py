"""Read-only SPARQL validation and a hard deadline for query evaluation."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from fastapi import HTTPException
from pyparsing import ParseBaseException, ParseResults
from rdflib.plugins.sparql.parser import parseQuery
from rdflib.plugins.sparql.parserutils import CompValue

WORKER = Path(__file__).with_name("query_worker.py")
QUERY_FORMS = {"SelectQuery", "AskQuery", "ConstructQuery", "DescribeQuery"}


def validate_query(query):
    try:
        tree = parseQuery(query)
    except (ValueError, RecursionError, ParseBaseException) as exc:
        raise ValueError("expected a valid read-only SPARQL query") from exc
    # Iterative traversal covers federation in nested queries and EXISTS blocks.
    if tree[1].name not in QUERY_FORMS:
        raise ValueError("expected a read-only SPARQL query")
    needs_store = tree[1].name == "DescribeQuery"
    parts = [tree]
    while parts:
        node = parts.pop()
        if isinstance(node, CompValue):
            if node.name in {"ServiceGraphPattern", "DatasetClause"}:
                raise ValueError("SERVICE and external dataset clauses are disabled")
            if node.name in {"TriplesBlock", "GraphGraphPattern"}:
                needs_store = True
            parts.extend(node.values())
        elif isinstance(node, (ParseResults, list, tuple)):
            parts.extend(node)
    return needs_store


class QueryBudget:
    def __init__(self, store, *, timeout=5.0, concurrency=2):
        self.store = store
        self.timeout = timeout
        self.slots = asyncio.Semaphore(concurrency)

    def _execute(self, query, limit, deadline):
        try:
            needs_store = validate_query(query)
        except ValueError as exc:
            return {"error": str(exc)}
        if not needs_store:
            return self._worker("--empty", query, limit, deadline)
        with tempfile.TemporaryDirectory(prefix="context-sparql-") as directory:
            snapshot = Path(directory) / "store"
            self.store._store.backup(str(snapshot))
            return self._worker(str(snapshot), query, limit, deadline)

    def _worker(self, source, query, limit, deadline):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        process = subprocess.run([sys.executable, str(WORKER), source],
                                 input=json.dumps({"query": query, "limit": limit}), text=True,
                                 capture_output=True, timeout=remaining, check=True)
        return json.loads(process.stdout)

    async def query(self, query, limit):
        deadline = time.monotonic() + self.timeout
        try:
            await asyncio.wait_for(self.slots.acquire(), self.timeout)
        except TimeoutError as exc:
            raise HTTPException(504, "SPARQL query deadline exceeded") from exc
        task = asyncio.create_task(asyncio.to_thread(self._execute, query, limit + 1, deadline))
        def release_slot(completed):
            self.slots.release()
            if not completed.cancelled():
                completed.exception()

        task.add_done_callback(release_slot)
        try:
            response = await asyncio.wait_for(asyncio.shield(task), max(0, deadline - time.monotonic()))
        except (TimeoutError, subprocess.TimeoutExpired) as exc:
            raise HTTPException(504, "SPARQL query deadline exceeded") from exc
        except (OSError, subprocess.CalledProcessError, ValueError) as exc:
            raise HTTPException(503, "SPARQL query worker unavailable") from exc
        if "error" in response:
            raise HTTPException(400, response["error"])
        rows = response["rows"]
        return {"rows": rows[:limit], "limit": limit, "truncated": len(rows) > limit}
