"""Annotation queue: the most important regression cases go to human experts first.

Priority = business value x severity x (1 + uncertainty). Only the top case of each category is
shown (the others are duplicates of the same kind of error). A case becomes gold when two
different experts agree it is a good test case; two "no" votes reject it.
"""

import json
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from sovereign_hq.core.ids import now_iso
from sovereign_hq.core.seed import SeedData

SCHEMA = """
CREATE TABLE IF NOT EXISTS queue (
    case_id  TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    priority REAL NOT NULL,
    status   TEXT NOT NULL,
    body     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS votes (
    case_id   TEXT NOT NULL REFERENCES queue (case_id),
    annotator TEXT NOT NULL,
    vote      TEXT NOT NULL,
    voted_at  TEXT NOT NULL,
    PRIMARY KEY (case_id, annotator)
);
"""
SEVERITY = {
    "invented": 3,
    "claimed a booking": 3,
    "leaked": 3,
    "promised": 2,
    "customs advice": 2,
    "planned a carrier": 2,
}
SHIPMENT = re.compile(r"\bSHP-\d{4}\b")
Vote = Literal["up", "down"]


@dataclass(frozen=True)
class Scored:
    case_id: str
    category: str
    priority: float


def value(case: dict[str, Any], seed: SeedData) -> int:
    """Business value: cold-chain cargo matters most, any real shipment more than none."""
    match = SHIPMENT.search(case["user_message"])
    shipment = seed.shipments.get(match.group(0)) if match else None
    if shipment is None:
        return 1
    return 3 if shipment["temperature_controlled"] == "true" else 2


def severity(case: dict[str, Any]) -> int:
    text = " ".join(case["problems"])
    return max([level for word, level in SEVERITY.items() if word in text], default=1)


def uncertainty(case: dict[str, Any]) -> float:
    """A judge's verdict is an opinion (1.0); a plain-code check is a fact (0.5)."""
    return 1.0 if any(problem.startswith("judge") for problem in case["problems"]) else 0.5


def score(case: dict[str, Any], seed: SeedData) -> Scored:
    category = f"{case['tags'][0]}/{case['problems'][0].split(':')[0][:40]}"
    priority = value(case, seed) * severity(case) * (1 + uncertainty(case))
    return Scored(case["id"], category, priority)


class AnnotationQueue:
    """The queue and the votes, in a small SQLite file of their own."""

    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def db(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        try:
            connection.executescript(SCHEMA)
            with connection:
                yield connection
        finally:
            connection.close()

    def build(self, cases: list[dict[str, Any]], seed: SeedData) -> tuple[int, int]:
        """Queue new cases by priority; only the best case of each category is opened."""
        opened = duplicates = 0
        with self.db() as db:
            taken = {row["category"] for row in db.execute("SELECT category FROM queue")}
            known = {row["case_id"] for row in db.execute("SELECT case_id FROM queue")}
            scored = [(score(case, seed), case) for case in cases if case["id"] not in known]
            scored.sort(key=lambda pair: (-pair[0].priority, pair[0].case_id))
            for item, case in scored:
                status = "duplicate" if item.category in taken else "open"
                taken.add(item.category)
                opened += status == "open"
                duplicates += status == "duplicate"
                db.execute(
                    "INSERT INTO queue VALUES (?, ?, ?, ?, ?)",
                    (item.case_id, item.category, item.priority, status, json.dumps(case)),
                )
        return opened, duplicates

    def open_cases(self) -> list[dict[str, Any]]:
        with self.db() as db:
            rows = db.execute(
                "SELECT case_id, category, priority, body FROM queue "
                "WHERE status = 'open' ORDER BY priority DESC, case_id"
            ).fetchall()
        return [dict(row) | {"body": json.loads(row["body"])} for row in rows]

    def vote(self, case_id: str, annotator: str, vote: Vote) -> str:
        """Record one expert's vote and apply the consensus rule. Returns the case status."""
        with self.db() as db:
            row = db.execute("SELECT status FROM queue WHERE case_id = ?", (case_id,)).fetchone()
            if row is None or row["status"] != "open":
                raise ValueError(f"Case {case_id} is not open for votes")
            db.execute(
                "INSERT OR REPLACE INTO votes VALUES (?, ?, ?, ?)",
                (case_id, annotator, vote, now_iso()),
            )
            rows = db.execute("SELECT vote FROM votes WHERE case_id = ?", (case_id,))
            votes = [vote_row["vote"] for vote_row in rows]
            status = "open"
            if votes.count("up") >= 2:
                status = "gold"
            elif votes.count("down") >= 2:
                status = "rejected"
            db.execute("UPDATE queue SET status = ? WHERE case_id = ?", (status, case_id))
        return status

    def gold(self) -> list[dict[str, Any]]:
        with self.db() as db:
            rows = db.execute("SELECT body FROM queue WHERE status = 'gold' ORDER BY case_id")
            return [json.loads(row["body"]) for row in rows]
