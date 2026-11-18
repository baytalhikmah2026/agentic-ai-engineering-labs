"""Conversation threads: one ID per conversation, owned by one user, saved in SQLite."""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sovereign_hq.core.db import open_db
from sovereign_hq.core.ids import new_id, now_iso
from sovereign_hq.llm.budget import estimate_tokens

USER_ID = re.compile(r"^[a-z][a-z0-9_]{1,31}$")


class ThreadAccessError(PermissionError):
    """The thread does not exist, or it belongs to another user."""


@dataclass(frozen=True)
class Thread:
    thread_id: str
    user_id: str
    profile: str
    created_at: str


@dataclass
class History:
    """The messages that fit the token limit, oldest first, and how many were left out."""

    messages: list[dict[str, str]] = field(default_factory=list)
    dropped: int = 0


class SessionStore:
    """Creates threads, checks who owns them, and saves and loads their messages."""

    def __init__(self, state_db: Path) -> None:
        self.state_db = state_db

    def open_thread(
        self, user_id: str, thread_id: str | None = None, profile: str = "dispatcher"
    ) -> Thread:
        """Start a new thread, or reopen one of this user's threads (session affinity)."""
        if not USER_ID.match(user_id):
            raise ValueError(
                f"User ID {user_id!r} is not valid: use 2-32 lower-case letters, digits or _."
            )
        with open_db(self.state_db) as db:
            if thread_id is None:
                thread = Thread(new_id("thr"), user_id, profile, now_iso())
                db.execute(
                    "INSERT INTO threads (thread_id, user_id, profile, created_at)"
                    " VALUES (?, ?, ?, ?)",
                    (thread.thread_id, thread.user_id, thread.profile, thread.created_at),
                )
                return thread
            row = db.execute("SELECT * FROM threads WHERE thread_id = ?", (thread_id,)).fetchone()
        if row is None or row["user_id"] != user_id:
            raise ThreadAccessError(f"Thread {thread_id} is not one of {user_id}'s conversations.")
        return Thread(row["thread_id"], row["user_id"], row["profile"], row["created_at"])

    def append(self, thread_id: str, role: str, content: str) -> int:
        """Add one message at the end of the thread and return its sequence number."""
        with open_db(self.state_db) as db:
            seq = db.execute(
                "SELECT COALESCE(MAX(seq), 0) + 1 FROM messages WHERE thread_id = ?", (thread_id,)
            ).fetchone()[0]
            db.execute(
                "INSERT INTO messages (thread_id, seq, role, content, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (thread_id, seq, role, content, now_iso()),
            )
        return seq

    def messages(self, thread_id: str) -> list[dict[str, str]]:
        """Every message of the thread, oldest first."""
        with open_db(self.state_db) as db:
            rows = db.execute(
                "SELECT role, content FROM messages WHERE thread_id = ? ORDER BY seq", (thread_id,)
            ).fetchall()
        return [{"role": row["role"], "content": row["content"]} for row in rows]

    def records(self, thread_id: str) -> list[dict[str, Any]]:
        """Every message with its position and time, oldest first (for copying elsewhere)."""
        with open_db(self.state_db) as db:
            rows = db.execute(
                "SELECT seq, role, content, created_at FROM messages WHERE thread_id = ?"
                " ORDER BY seq",
                (thread_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def history(self, thread_id: str, max_tokens: int) -> History:
        """The newest messages that fit max_tokens (context pruning), oldest first."""
        everything = self.messages(thread_id)
        kept: list[dict[str, str]] = []
        for message in reversed(everything):
            if estimate_tokens([message, *kept]) > max_tokens:
                break
            kept.insert(0, message)
        return History(kept, len(everything) - len(kept))

    def threads(self, user_id: str) -> list[tuple[Thread, int]]:
        """All threads of one user with their number of messages, oldest first."""
        with open_db(self.state_db) as db:
            rows = db.execute(
                "SELECT t.thread_id, t.user_id, t.profile, t.created_at, COUNT(m.seq) AS n"
                " FROM threads t LEFT JOIN messages m ON m.thread_id = t.thread_id"
                " WHERE t.user_id = ? GROUP BY t.thread_id ORDER BY t.created_at",
                (user_id,),
            ).fetchall()
        return [
            (Thread(r["thread_id"], r["user_id"], r["profile"], r["created_at"]), r["n"])
            for r in rows
        ]
