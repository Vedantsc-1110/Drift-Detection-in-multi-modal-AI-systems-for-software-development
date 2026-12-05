"""Append-only SQLite event log (§7.3 Step 9, PART4 Task 4.8).

Rows: change event details (commit SHA, file paths, timestamp), new version
ID, affected agents with severity scores and remediation actions. The class
exposes NO delete or update path — append-only by construction. No network.
"""

from __future__ import annotations

from contextlib import closing, contextmanager
import datetime
import json
import sqlite3
from pathlib import Path

SCHEMA = """CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  commit_sha TEXT NOT NULL,
  files TEXT NOT NULL,
  timestamp TEXT NOT NULL,
  version_id TEXT NOT NULL,
  agent TEXT NOT NULL,
  severity REAL NOT NULL,
  remediation TEXT NOT NULL
)"""


@contextmanager
def _connection(path):
    """Commit or roll back the transaction and close the handle promptly."""
    with closing(sqlite3.connect(path)) as connection, connection:
        yield connection


class EventLog:
    """Append-only log. Reader: rows(). No writers besides log_event()."""

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with _connection(self.path) as connection:
            connection.execute(SCHEMA)
            connection.executescript("""
                CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
                    BEGIN SELECT RAISE(ABORT, 'event log is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
                    BEGIN SELECT RAISE(ABORT, 'event log is append-only'); END;
            """)
            connection.commit()

    def log_event(self, commit_sha: str, files: list, version_id: str,
                  agent: str, severity: float, remediation: str,
                  timestamp: str = "") -> int:
        """Append one row; return its id."""
        with _connection(self.path) as connection:
            cursor = connection.execute(
                "INSERT INTO events (commit_sha, files, timestamp, version_id,"
                " agent, severity, remediation) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (commit_sha, json.dumps(sorted(files)),
                 timestamp or datetime.datetime.now(datetime.timezone.utc).isoformat(),
                 version_id, agent, float(severity), remediation))
            connection.commit()
            return int(cursor.lastrowid)

    def rows(self) -> list:
        """All rows in append order."""
        with _connection(self.path) as connection:
            data = connection.execute(
                "SELECT id, commit_sha, files, timestamp, version_id, agent,"
                " severity, remediation FROM events ORDER BY id").fetchall()
        return [{"id": r[0], "commit_sha": r[1], "files": json.loads(r[2]),
                 "timestamp": r[3], "version_id": r[4], "agent": r[5],
                 "severity": r[6], "remediation": r[7]} for r in data]


class ContextEventLog:
    """Append-only audit events for the Revision 2 registry and assessments."""

    def __init__(self, path):
        self.path = Path(path)
        with _connection(self.path) as connection:
            connection.execute("""CREATE TABLE IF NOT EXISTS context_events (
                id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, event TEXT NOT NULL, detail TEXT NOT NULL
            )""")
            connection.execute("BEGIN IMMEDIATE")
            if "event_key" not in {row[1] for row in connection.execute("PRAGMA table_info(context_events)")}:
                connection.execute("ALTER TABLE context_events ADD COLUMN event_key TEXT")
            connection.executescript("""
                CREATE UNIQUE INDEX IF NOT EXISTS context_events_key ON context_events(event_key);
                CREATE TRIGGER IF NOT EXISTS context_events_no_update BEFORE UPDATE ON context_events
                    BEGIN SELECT RAISE(ABORT, 'event log is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS context_events_no_delete BEFORE DELETE ON context_events
                    BEGIN SELECT RAISE(ABORT, 'event log is append-only'); END;
            """)

    def log(self, event, detail, *, key=None):
        serialized = json.dumps(detail, ensure_ascii=False, sort_keys=True)
        with _connection(self.path) as connection:
            cursor = connection.execute(
                "INSERT INTO context_events(timestamp, event, detail, event_key) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(event_key) DO NOTHING",
                (datetime.datetime.now(datetime.timezone.utc).isoformat(), event, serialized, key))
            return cursor.lastrowid if cursor.rowcount else connection.execute(
                "SELECT id FROM context_events WHERE event_key = ?", (key,)).fetchone()[0]

    def by_key(self, key):
        with _connection(self.path) as connection:
            row = connection.execute("SELECT detail FROM context_events WHERE event_key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def remediation_status(self, agent, patch):
        """Return the latest actual execution event for a delivered patch."""
        with _connection(self.path) as connection:
            row = connection.execute(
                "SELECT id, timestamp, event, detail FROM context_events "
                "WHERE event IN ('remediation_started','remediation_prepared','remediation_failed','remediation_succeeded') "
                "AND json_extract(detail, '$.agent') = ? AND json_extract(detail, '$.patch') = ? "
                "ORDER BY id DESC LIMIT 1", (agent, patch)).fetchone()
        if row is None:
            return None
        event_id, stamp, event, raw = row
        detail = json.loads(raw)
        return {"event_id": event_id, "timestamp": stamp, "state": event.removeprefix("remediation_"),
                "error": detail.get("error")}

    def read(self, *, limit=50, after=None, before=None, kind=None, agent=None, run=None):
        filters, values = [], []
        for clause, value in (("id > ?", after), ("id < ?", before), ("event = ?", kind)):
            if value is not None:
                filters.append(clause)
                values.append(value)
        if agent is not None:
            filters.append("EXISTS (SELECT 1 FROM json_each(detail, '$.agents') WHERE key = ?)")
            values.append(agent)
        if run is not None:
            filters.append("json_extract(detail, '$.run') = ?")
            values.append(run)
        where = " WHERE " + " AND ".join(filters) if filters else ""
        order = "ASC" if after is not None else "DESC"
        with _connection(self.path) as connection:
            rows = connection.execute(
                "SELECT id, timestamp, event, detail FROM context_events" + where + f" ORDER BY id {order} LIMIT ?",
                [*values, limit]).fetchall()
        return [{"id": key, "timestamp": stamp, "event": name, "detail": json.loads(detail)}
                for key, stamp, name, detail in rows]

    def event(self, key):
        with _connection(self.path) as connection:
            row = connection.execute("SELECT timestamp, event, detail FROM context_events WHERE id = ?", (key,)).fetchone()
        return {"id": key, "timestamp": row[0], "event": row[1], "detail": json.loads(row[2])} if row else None

    def rows(self, *, limit=None, event=None):
        with _connection(self.path) as connection:
            rows = connection.execute(
                "SELECT id, timestamp, event, detail FROM context_events "
                "WHERE (? IS NULL OR event = ?) ORDER BY id DESC LIMIT ?",
                (event, event, -1 if limit is None else limit)).fetchall()
        return [{"id": key, "timestamp": timestamp, "event": name, "detail": json.loads(detail)}
                for key, timestamp, name, detail in reversed(rows)]
