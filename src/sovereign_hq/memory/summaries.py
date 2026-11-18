"""Summaries with raw record preservation: each summary fact points to its source message."""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from sovereign_hq.core.db import open_db
from sovereign_hq.core.ids import new_id, now_iso
from sovereign_hq.llm.client import LLM
from sovereign_hq.llm.structured import generate_structured

SUMMARIZE = """Summarise the conversation below in at most 600 characters.
Then list up to 10 key facts. Write IDs, numbers and names in each fact exactly as they
appear in the messages, and give the number (#) of the message each fact comes from."""
# Anchors are the details a summary must never bend: IDs such as SHP-1003, and numbers.
ANCHOR = re.compile(r"[A-Z]{3}-\d+|\d+(?:[.,]\d+)?")


class SummaryFact(BaseModel):
    claim: str = Field(min_length=3, max_length=200)
    source_seq: int = Field(ge=1, description="number of the message this fact comes from")


class ThreadSummary(BaseModel):
    summary: str = Field(min_length=3, max_length=600)
    facts: list[SummaryFact] = Field(max_length=10)


@dataclass(frozen=True)
class StoredSummary:
    summary_id: str
    thread_id: str
    version: int
    upto_seq: int
    content: ThreadSummary
    drift: float
    created_at: str


@dataclass
class Audit:
    """The share of facts the raw records do not support, and which ones."""

    drift: float = 0.0
    unsupported: list[str] = field(default_factory=list)


class SummaryStore:
    """Every version of every thread's summary; the raw messages are never touched."""

    def __init__(self, state_db: Path) -> None:
        self.state_db = state_db

    def latest(self, thread_id: str) -> StoredSummary | None:
        with open_db(self.state_db) as db:
            row = db.execute(
                "SELECT * FROM summaries WHERE thread_id = ? ORDER BY version DESC LIMIT 1",
                (thread_id,),
            ).fetchone()
        if row is None:
            return None
        content = ThreadSummary(summary=row["text"], facts=json.loads(row["facts"]))
        return StoredSummary(
            row["summary_id"],
            row["thread_id"],
            row["version"],
            row["upto_seq"],
            content,
            row["drift"],
            row["created_at"],
        )

    def save(
        self, thread_id: str, upto_seq: int, content: ThreadSummary, drift: float
    ) -> StoredSummary:
        previous = self.latest(thread_id)
        stored = StoredSummary(
            new_id("sum"),
            thread_id,
            previous.version + 1 if previous else 1,
            upto_seq,
            content,
            drift,
            now_iso(),
        )
        facts = json.dumps([fact.model_dump() for fact in content.facts])
        with open_db(self.state_db) as db:
            db.execute(
                "INSERT INTO summaries (summary_id, thread_id, version, upto_seq, text, facts,"
                " drift, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    stored.summary_id,
                    thread_id,
                    stored.version,
                    upto_seq,
                    content.summary,
                    facts,
                    drift,
                    stored.created_at,
                ),
            )
        return stored


def summarize(llm: LLM, records: list[dict[str, Any]]) -> ThreadSummary:
    """Ask the model for a short summary plus facts that cite their source messages."""
    transcript = "\n".join(f"#{r['seq']} {r['role']}: {r['content']}" for r in records)
    messages = [
        {"role": "system", "content": SUMMARIZE},
        {"role": "user", "content": transcript},
    ]
    return generate_structured(llm, messages, ThreadSummary)


def audit(summary: ThreadSummary, records: list[dict[str, Any]]) -> Audit:
    """The auditor: every ID and number in a fact must appear in the message it cites."""
    by_seq = {record["seq"]: record["content"] for record in records}
    unsupported = []
    for fact in summary.facts:
        source = by_seq.get(fact.source_seq)
        if source is None or any(anchor not in source for anchor in ANCHOR.findall(fact.claim)):
            unsupported.append(fact.claim)
    drift = len(unsupported) / len(summary.facts) if summary.facts else 0.0
    return Audit(drift, unsupported)


def summarize_thread(
    llm: LLM, store: SummaryStore, thread_id: str, records: list[dict[str, Any]]
) -> tuple[StoredSummary, Audit]:
    """Write a new summary from the raw records and check it straight away."""
    content = summarize(llm, records)
    result = audit(content, records)
    return store.save(thread_id, records[-1]["seq"], content, result.drift), result


def audit_and_reanchor(
    llm: LLM,
    store: SummaryStore,
    thread_id: str,
    records: list[dict[str, Any]],
    max_drift: float,
) -> tuple[Audit, StoredSummary | None]:
    """Check the latest summary; if its drift reaches max_drift, rebuild it from the raw records."""
    latest = store.latest(thread_id)
    if latest is None:
        return Audit(), None
    result = audit(latest.content, records)
    if result.drift < max_drift:
        return result, None
    fresh, _ = summarize_thread(llm, store, thread_id, records)
    return result, fresh
