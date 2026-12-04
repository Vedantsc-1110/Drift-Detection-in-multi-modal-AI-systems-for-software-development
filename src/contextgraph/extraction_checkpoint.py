"""Restartable source parsing checkpoint for the deterministic contract build."""

from contextlib import closing, contextmanager
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
from platform import python_version
import sqlite3
import zlib


def parser_fingerprint():
    package = Path(__file__).resolve().parent
    modules = [package / name for name in ("__init__.py", "contract_pipeline.py", "facts.py", "provenance.py")]
    modules.extend(sorted((package / "parsers").glob("*.py")))
    digest = sha256()
    digest.update(python_version().encode() + b"\0")
    for module in modules:
        digest.update(module.name.encode() + b"\0" + sha256(module.read_bytes()).digest())
    for name in ("lxml", "PyYAML", "tree-sitter", "tree-sitter-java", "dekobon-tree-sitter-groovy"):
        try:
            installed = version(name)
        except PackageNotFoundError:
            installed = "absent"
        digest.update(f"{name}={installed}\0".encode())
    return digest.hexdigest()


def writer_fingerprint():
    package = Path(__file__).resolve().parent
    digest = sha256()
    digest.update(parser_fingerprint().encode())
    for name in ("assertions.py", "contract_store.py", "serializer.py", "triple_builder.py"):
        digest.update(sha256((package / name).read_bytes()).digest())
    for name in ("rdflib", "pyoxigraph"):
        digest.update(f"{name}={version(name)}\0".encode())
    return digest.hexdigest()


@contextmanager
def extraction_lock(directory):
    # Separate database so the lock spans commits to the parser checkpoint.
    with closing(sqlite3.connect(directory / ".extraction-lock.sqlite", timeout=0)) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                raise ValueError(f"another extraction is using {directory}") from exc
            raise
        yield


class ExtractionCheckpoint:
    def __init__(self, connection, context, interval):
        self.connection = connection
        self.context = context
        self.interval = interval
        self.pending = 0
        self.connection.execute(
            "CREATE TABLE IF NOT EXISTS sources (path TEXT PRIMARY KEY, digest TEXT NOT NULL, "
            "context TEXT NOT NULL, payload BLOB)")

    def lookup(self, path, digest):
        row = self.connection.execute("SELECT digest, context, payload FROM sources WHERE path=?", (path,)).fetchone()
        changed = row is None or row[0] != digest
        if changed or row[1] != self.context:
            return changed, False, None
        try:
            return False, True, json.loads(zlib.decompress(row[2])) if row[2] is not None else None
        except (ValueError, zlib.error):
            return False, False, None

    def save(self, path, digest, extracted):
        payload = None
        if extracted is not None:
            payload = zlib.compress(json.dumps(extracted, separators=(",", ":")).encode(), level=1)
        self.connection.execute("INSERT OR REPLACE INTO sources VALUES (?, ?, ?, ?)",
                                (path, digest, self.context, payload))
        self.pending += 1
        if self.pending >= self.interval:
            self.finish()

    def finish(self):
        self.connection.commit()
        self.pending = 0


@contextmanager
def open_checkpoint(directory, root_name, interval):
    with closing(sqlite3.connect(directory / ".extraction-checkpoint.sqlite")) as connection:
        checkpoint = ExtractionCheckpoint(connection, f"{root_name}:{parser_fingerprint()}", interval)
        yield checkpoint
        checkpoint.finish()
