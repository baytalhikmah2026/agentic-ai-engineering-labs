"""Dynamic routing: triage each task by blast radius, then send it down the matching path."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from sovereign_hq.orchestration.supervisor import Worker

Risk = Literal["low", "medium", "high"]

# Words that reveal how much damage a wrong answer could do (its "blast radius").
HIGH_RISK = ("book", "cancel", "delete", "pay", "scale", "restart", "change")
MEDIUM_RISK = ("quote", "price", "compare", "plan", "choose", "recommend")
BULK = re.compile(r"\b(all|every|each)\b", re.IGNORECASE)
SHIPMENT_ID = re.compile(r"SHP-\d{4}")


@dataclass(frozen=True)
class Triage:
    risk: Risk
    reason: str


def triage(task: str) -> Triage:
    """Classify a task by its blast radius, with plain rules anyone can read."""
    words = task.lower()
    for word in HIGH_RISK:
        if re.search(rf"\b{word}", words):
            return Triage("high", f"'{word}' changes records or spends money")
    for word in MEDIUM_RISK:
        if re.search(rf"\b{word}", words):
            return Triage("medium", f"'{word}' needs judgement but changes nothing")
    return Triage("low", "a simple lookup")


def security_check(task: str, known_ids: set[str]) -> list[str]:
    """The checkpoint every high-risk task must pass before any agent sees it."""
    problems = []
    ids = set(SHIPMENT_ID.findall(task))
    if len(ids) != 1:
        problems.append("A high-risk task must name exactly one shipment ID.")
    elif not ids <= known_ids:
        problems.append(f"{ids.pop()} is not in the records.")
    if BULK.search(task):
        problems.append("Bulk changes ('all', 'every', 'each') are not allowed for agents.")
    return problems


@dataclass(frozen=True)
class Routed:
    task: str
    risk: Risk
    reason: str
    path: str
    answer: str


class Router:
    """Low risk to the small model, medium to the main model, high through a checkpoint."""

    def __init__(
        self,
        paths: dict[Risk, tuple[str, Worker]],
        known_ids: set[str],
        on_event: Callable[[str, str], None] | None = None,
    ) -> None:
        self.paths = paths  # risk -> (path name, worker)
        self.known_ids = known_ids
        self.on_event = on_event or (lambda kind, text: None)

    def handle(self, task: str) -> Routed:
        found = triage(task)
        name, worker = self.paths[found.risk]
        self.on_event("triage", f"{found.risk}: {found.reason} -> {name}")
        if found.risk == "high":
            problems = security_check(task, self.known_ids)
            if problems:
                refusal = "Refused by the security checkpoint: " + " ".join(problems)
                return Routed(task, found.risk, found.reason, "checkpoint", refusal)
        return Routed(task, found.risk, found.reason, name, worker(task))
