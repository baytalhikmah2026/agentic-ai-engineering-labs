"""Parallel reasoning windows: branches work at once, sync on a heartbeat, and merge findings."""

import asyncio
import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field

from sovereign_hq.llm.client import LLM
from sovereign_hq.llm.structured import generate_structured

STOPWORDS = {"the", "a", "an", "is", "are", "with", "by", "of", "to", "for", "and", "it"}


def meaning_hash(text: str) -> str:
    """A fingerprint of what a text says, not how: case, punctuation and order don't matter."""
    words = sorted(set(re.findall(r"[a-z0-9]+", text.lower())) - STOPWORDS)
    return hashlib.sha256(" ".join(words).encode()).hexdigest()[:12]


@dataclass(frozen=True)
class Finding:
    key: str  # what the finding is about, such as "carrier"
    value: str
    confidence: float


@dataclass
class Entry:
    finding: Finding
    sources: list[str]
    conflicts: list[str] = field(default_factory=list)


class SharedBoard:
    """Shared state for the branches; merges a new finding with what is already there."""

    def __init__(self) -> None:
        self.entries: dict[str, Entry] = {}

    def snapshot(self) -> dict[str, str]:
        return {key: entry.finding.value for key, entry in self.entries.items()}

    def write(self, finding: Finding, source: str) -> str:
        current = self.entries.get(finding.key)
        if current is None:
            self.entries[finding.key] = Entry(finding, [source])
            return "new"
        if meaning_hash(current.finding.value) == meaning_hash(finding.value):
            current.sources.append(source)
            return "agrees"
        note = f"{source}: {finding.value} ({finding.confidence:.2f})"
        if finding.confidence > current.finding.confidence:
            older = f"{current.sources[0]}: {current.finding.value}"
            self.entries[finding.key] = Entry(finding, [source], [*current.conflicts, older])
            return "replaced"
        current.conflicts.append(note)
        return "kept"


BranchWorker = Callable[[str, dict[str, str]], list[Finding]]  # task + known facts -> findings


@dataclass
class Branch:
    name: str
    tasks: list[str]
    worker: BranchWorker


class ParallelSession:
    """Runs branches side by side; before each step a branch waits for the heartbeat and pulls."""

    def __init__(self, branches: list[Branch], board: SharedBoard, beat_seconds: float = 0.2):
        self.branches = branches
        self.board = board
        self.beat_seconds = beat_seconds
        self.beats = 0
        self.log: list[str] = []
        self._beat = asyncio.Event()

    async def heartbeat(self) -> None:
        while True:
            await asyncio.sleep(self.beat_seconds)
            self.beats += 1
            self._beat.set()
            self._beat.clear()

    async def run_branch(self, branch: Branch) -> None:
        for task in branch.tasks:
            await self._beat.wait()  # sync point: everyone pulls the latest state on a beat
            known = self.board.snapshot()
            findings = await asyncio.to_thread(branch.worker, task, known)
            for finding in findings:
                outcome = self.board.write(finding, branch.name)
                self.log.append(f"beat {self.beats}: {branch.name} {finding.key} -> {outcome}")

    async def run(self) -> None:
        ticker = asyncio.create_task(self.heartbeat())
        try:
            await asyncio.gather(*(self.run_branch(branch) for branch in self.branches))
        finally:
            ticker.cancel()


class FindingItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(pattern=r"^[a-z_]{3,20}$", description="topic, e.g. carrier or documents")
    value: str = Field(min_length=2)
    confidence: float = Field(ge=0, le=1)


class FindingsReply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    findings: list[FindingItem] = Field(max_length=3)


def make_branch_worker(llm: LLM, outlook: str, facts: dict) -> BranchWorker:
    """A branch backed by the model: it sees the facts and what the other branches found."""

    def work(task: str, known: dict[str, str]) -> list[Finding]:
        messages = [
            {"role": "system", "content": f"You are one parallel reasoning branch. {outlook}"},
            {
                "role": "user",
                "content": f"Task: {task}\nFacts: {json.dumps(facts)}\n"
                f"Found so far by all branches: {json.dumps(known)}\n"
                "Reply with JSON: findings (key, value, confidence), at most three.",
            },
        ]
        reply = generate_structured(llm, messages, FindingsReply)
        return [Finding(item.key, item.value, item.confidence) for item in reply.findings]

    return work
