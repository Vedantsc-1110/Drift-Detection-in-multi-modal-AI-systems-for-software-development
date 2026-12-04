"""Immutable context versions + SQLite manifest (§7.3 Step 3, PART4 Task 4.4).

Versioning discipline: V(n+1) is a NEW Turtle file; unchanged triples copy
from V(n); triples touching removed subjects (as subject OR object, so
dangling edges cannot survive a rename) drop; V(n) files are never mutated
(write-once guard). The SQLite manifest records {version_id, graph_uri,
file, commit_sha, created_at, triples}. Time travel = parse the version
file back. No network access.
"""

from __future__ import annotations

from contextlib import closing
import datetime
import hashlib
import os
import re
import sqlite3
import tempfile
from pathlib import Path

import rdflib

SCHEMA = """CREATE TABLE IF NOT EXISTS versions (
  version_id TEXT PRIMARY KEY,
  graph_uri TEXT NOT NULL,
  file TEXT NOT NULL,
  commit_sha TEXT NOT NULL,
  created_at TEXT NOT NULL,
  triples INTEGER NOT NULL,
  parent_id TEXT,
  sha256 TEXT
)"""


def _connect(manifest_path: Path) -> sqlite3.Connection:
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(manifest_path)
    connection.execute(SCHEMA)
    fields = {column[1] for column in connection.execute("PRAGMA table_info(versions)")}
    if not {"parent_id", "sha256"} <= fields:
        connection.execute("BEGIN IMMEDIATE")
        fields = {column[1] for column in connection.execute("PRAGMA table_info(versions)")}
        for name in ("parent_id", "sha256"):
            if name not in fields:
                connection.execute(f"ALTER TABLE versions ADD COLUMN {name} TEXT")
        connection.commit()
    return connection


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _legacy_file(version_id):
    if not isinstance(version_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", version_id):
        raise ValueError("invalid context version identifier")
    return f"version_{version_id}.ttl"


def _load_legacy(connection, store_dir, version_id):
    path = _legacy_file(version_id)
    row = connection.execute("SELECT sha256 FROM versions WHERE version_id = ?", (version_id,)).fetchone()
    if row is None:
        raise FileNotFoundError(f"context version {version_id!r} has no committed manifest")
    data = verified_blob(store_dir, path, row[0]) if row[0] else (store_dir / path).read_bytes()
    return rdflib.Graph().parse(data=data, format="turtle")


def create_version(store_dir, version_id: str, new_triples, removed: set,
                   commit_sha: str, graph_uri: str, prev_id: str | None = None,
                   created_at: str = "") -> dict:
    """Write an immutable legacy-format version and atomically record its parent and checksum."""
    from rdflib.compare import isomorphic

    store_dir = Path(store_dir)
    path = store_dir / _legacy_file(version_id)
    new_triples, removed = tuple(new_triples), set(removed)
    with closing(_connect(store_dir / "manifest.sqlite")) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        if connection.execute("SELECT 1 FROM versions WHERE version_id = ?", (version_id,)).fetchone():
            raise ValueError(f"version {version_id} already exists: versions are immutable")
        merged = rdflib.Graph()
        new_pairs = {(s, p) for s, p, _ in new_triples}
        if prev_id is not None:
            for s, p, o in _load_legacy(connection, store_dir, prev_id):
                if str(s) not in removed and str(o) not in removed and (s, p) not in new_pairs:
                    merged.add((s, p, o))
        for triple in new_triples:
            merged.add(triple)
        data = merged.serialize(format="turtle", encoding="utf-8")
        if path.exists():
            # A crash can leave a durable file before its manifest transaction commits.
            original = path.read_bytes()
            if not isomorphic(merged, rdflib.Graph().parse(data=original, format="turtle")):
                raise ValueError(f"uncommitted version file differs from requested content: {path}")
            data = original
        else:
            _publish_blob(path, data)
        row = {"version_id": version_id, "graph_uri": graph_uri, "file": path.name,
               "commit_sha": commit_sha, "created_at": created_at or _now(), "triples": len(merged),
               "parent_id": prev_id, "sha256": hashlib.sha256(data).hexdigest()}
        connection.execute(
            """INSERT INTO versions(version_id, graph_uri, file, commit_sha, created_at, triples, parent_id, sha256)
               VALUES (:version_id, :graph_uri, :file, :commit_sha, :created_at, :triples, :parent_id, :sha256)""",
            row)
    return row


def load_version(store_dir, version_id: str) -> rdflib.Graph:
    """Read a committed snapshot and verify its checksum when recorded."""
    store_dir = Path(store_dir)
    with closing(_connect(store_dir / "manifest.sqlite")) as connection, connection:
        return _load_legacy(connection, store_dir, version_id)


def manifest_rows(store_dir) -> list:
    """Read committed versions in publication order."""
    with closing(_connect(Path(store_dir) / "manifest.sqlite")) as connection, connection:
        connection.row_factory = sqlite3.Row
        return [dict(row) for row in connection.execute("SELECT * FROM versions ORDER BY rowid")]


def _publish_blob(target, data):
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            os.link(temp, target)
            if os.name != "nt":
                fd = os.open(target.parent, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        finally:
            temp.unlink(missing_ok=True)


def immutable_blob(directory, data, suffix):
    """Write and fsync bytes, then link the verified content-addressed artifact."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(data).hexdigest()
    target = directory / (digest + suffix)
    try:
        _publish_blob(target, data)
    except FileExistsError:
        if verified_blob(directory, target.name, digest) != data:
            raise ValueError(f"existing immutable artifact has different content: {target}")
    return {"file": target.name, "sha256": digest}


def verified_blob(directory, file, sha256):
    if Path(file).name != file:
        raise ValueError(f"invalid immutable artifact name: {file}")
    data = (Path(directory) / file).read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError(f"immutable artifact checksum mismatch: {file}")
    return data


class VersionJournal:
    """Durable publication and assessment stages. Each manifest row has one commit."""

    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "orchestration.sqlite"
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS commits (
                    commit_sha TEXT PRIMARY KEY, status TEXT NOT NULL, version_id TEXT UNIQUE,
                    manifest TEXT NOT NULL, assessment TEXT
                );
            """)

    def connect(self):
        return sqlite3.connect(self.path, timeout=5)

    def get(self, commit):
        import json
        with closing(self.connect()) as db, db:
            row = db.execute("SELECT status, manifest, assessment FROM commits WHERE commit_sha = ?",
                             (commit,)).fetchone()
        if row is None:
            return None
        status, manifest, assessment = row
        return {**json.loads(manifest), "status": status,
                "assessment": json.loads(assessment) if assessment else None}

    def head(self):
        with closing(self.connect()) as db, db:
            row = db.execute("SELECT commit_sha FROM commits WHERE status IN ('complete', 'ignored', 'rejected') "
                             "ORDER BY rowid DESC LIMIT 1").fetchone()
        return self.get(row[0]) if row else None

    def pending(self):
        with closing(self.connect()) as db, db:
            row = db.execute("SELECT commit_sha FROM commits WHERE status IN ('prepared', 'published') LIMIT 1").fetchone()
        return self.get(row[0]) if row else None

    def prepare(self, manifest, *, status="prepared"):
        import json
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM commits WHERE status IN ('prepared', 'published')").fetchone():
                raise ValueError("recover the pending context version before staging another commit")
            db.execute("INSERT INTO commits (commit_sha,status,version_id,manifest) VALUES (?,?,?,?)",
                       (manifest["commit_sha"], status, manifest.get("version_id"), json.dumps(manifest, sort_keys=True)))

    def transition(self, commit, previous, status, assessment=None):
        import json
        with closing(self.connect()) as db, db:
            cursor = db.execute(
                "UPDATE commits SET status = ?, assessment = COALESCE(?, assessment) WHERE commit_sha = ? AND status = ?",
                (status, json.dumps(assessment, sort_keys=True) if assessment is not None else None,
                 commit, previous))
            if cursor.rowcount != 1:
                raise ValueError(f"unexpected publication state for {commit}")

    def record_assessment(self, commit, assessment):
        self.transition(commit, "published", "published", assessment)

    def assessments(self):
        import json
        with closing(self.connect()) as db, db:
            return [json.loads(row[0]) for row in db.execute(
                "SELECT assessment FROM commits WHERE assessment IS NOT NULL ORDER BY rowid")]
