"""SQLite connection and schema migrations."""

from __future__ import annotations

import sqlite3
from pathlib import Path

# Each entry upgrades the schema by one version (PRAGMA user_version).
# All datetimes are stored as UTC ISO-8601 strings so they sort correctly as text.
MIGRATIONS: list[str] = [
    """
    CREATE TABLE tasks (
        id           INTEGER PRIMARY KEY,
        title        TEXT NOT NULL,
        notes        TEXT,
        due_at       TEXT,
        status       TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done')),
        created_at   TEXT NOT NULL,
        completed_at TEXT
    );
    CREATE TABLE reminders (
        id             INTEGER PRIMARY KEY,
        message        TEXT NOT NULL,
        task_id        INTEGER REFERENCES tasks(id) ON DELETE SET NULL,
        rrule          TEXT,            -- NULL = one-shot
        anchor_at      TEXT,            -- first occurrence; sets the time-of-day for recurring ones
        occurrence_at  TEXT,            -- the scheduled occurrence this fire belongs to
        next_fire_at   TEXT,            -- when it actually rings next (occurrence or snoozed time)
        status         TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'done', 'cancelled')),
        snooze_count   INTEGER NOT NULL DEFAULT 0,
        created_at     TEXT NOT NULL,
        last_fired_at  TEXT
    );
    CREATE INDEX idx_reminders_due ON reminders(status, next_fire_at);
    CREATE INDEX idx_tasks_status ON tasks(status, due_at);
    """,
]


def connect(path: Path | str) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if str(path) != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
    migrate(conn)
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for i, script in enumerate(MIGRATIONS[version:], start=version + 1):
        conn.executescript(f"BEGIN; {script}; PRAGMA user_version = {i}; COMMIT;")
