"""The headquarters' local state database (SQLite): bookings, approvals, conversations, memory."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS bookings (
    shipment_id TEXT PRIMARY KEY,
    carrier_id  TEXT NOT NULL,
    booked_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
    approval_id  TEXT PRIMARY KEY,
    created_at   TEXT NOT NULL,
    profile      TEXT NOT NULL,
    action       TEXT NOT NULL,
    action_input TEXT NOT NULL,
    messages     TEXT NOT NULL,
    step         INTEGER NOT NULL,
    status       TEXT NOT NULL DEFAULT 'pending',
    reason       TEXT NOT NULL DEFAULT '',
    decided_at   TEXT
);
CREATE TABLE IF NOT EXISTS threads (
    thread_id  TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL,
    profile    TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    thread_id  TEXT NOT NULL REFERENCES threads (thread_id),
    seq        INTEGER NOT NULL,
    role       TEXT NOT NULL,
    content    TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (thread_id, seq)
);
CREATE TABLE IF NOT EXISTS core_memory (
    user_id    TEXT NOT NULL,
    block      TEXT NOT NULL,
    content    TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, block)
);
CREATE TABLE IF NOT EXISTS summaries (
    summary_id TEXT PRIMARY KEY,
    thread_id  TEXT NOT NULL REFERENCES threads (thread_id),
    version    INTEGER NOT NULL,
    upto_seq   INTEGER NOT NULL,
    text       TEXT NOT NULL,
    facts      TEXT NOT NULL,
    drift      REAL NOT NULL,
    created_at TEXT NOT NULL
);
"""


@contextmanager
def open_db(path: Path) -> Iterator[sqlite3.Connection]:
    """Open the database, create missing tables, commit on success, and always close it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        connection.executescript(SCHEMA)
        with connection:
            yield connection
    finally:
        connection.close()
