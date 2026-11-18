"""Context efficiency for a swarm: share one prompt start, and fold old history into a hash."""

import hashlib
import json
from dataclasses import dataclass, field
from typing import Literal

from sovereign_hq.llm.budget import estimate_tokens
from sovereign_hq.llm.client import LLM

Layout = Literal["shared-first", "role-first"]

CHARTER = (
    "Caravan Logistics operations swarm. Every member follows these rules: quote IDs, use only "
    "the facts below, never promise dates that are not in the facts, answer in two sentences."
)


def swarm_prompt(layout: Layout, role: str, facts: dict) -> str:
    """The same pieces in two orders: shared parts first keeps a long common start."""
    shared = f"{CHARTER}\nFacts:\n{json.dumps(facts, indent=2)}"
    if layout == "shared-first":
        return f"{shared}\nYour role: {role}"
    return f"Your role: {role}\n{shared}"


def common_start(a: str, b: str) -> int:
    """How many characters two prompts share from the very beginning."""
    length = 0
    for left, right in zip(a, b, strict=False):
        if left != right:
            break
        length += 1
    return length


@dataclass(frozen=True)
class CallStats:
    layout: Layout
    role: str
    prompt_tokens: int
    processed_tokens: int
    prompt_ms: float

    @property
    def reused_pct(self) -> float:
        if not self.prompt_tokens:
            return 0.0
        return 100 * (1 - self.processed_tokens / self.prompt_tokens)


def measure_swarm(llm: LLM, layout: Layout, roles: list[str], facts: dict) -> list[CallStats]:
    """Ask each swarm member one short question in turn and record Ollama's prompt counters."""
    stats = []
    for role in roles:
        messages = [
            {"role": "system", "content": swarm_prompt(layout, role, facts)},
            {"role": "user", "content": "In one sentence: what is your next step?"},
        ]
        reply = llm.chat(messages, options={"num_predict": 24})
        stats.append(
            CallStats(
                layout, role, reply.prompt_tokens, reply.evaluated_prompt_tokens, reply.prompt_ms
            )
        )
    return stats


@dataclass
class HistoryWindow:
    """Keeps a conversation under a token budget by folding the oldest turns into a summary."""

    max_tokens: int
    keep_recent: int = 4
    messages: list[dict[str, str]] = field(default_factory=list)
    vault: dict[str, list[dict[str, str]]] = field(default_factory=dict)

    def add(self, role: str, content: str) -> None:
        self.messages.append({"role": role, "content": content})
        while estimate_tokens(self.messages) > self.max_tokens and self._fold():
            pass

    def _fold(self) -> bool:
        """Replace the oldest turns with one line: first sentences plus a hash to the raw text."""
        head = self.messages[: -self.keep_recent]
        foldable = [m for m in head if not is_fold(m)]
        if len(foldable) < 2:
            return False
        raw = json.dumps(foldable, sort_keys=True)
        ref = hashlib.sha256(raw.encode()).hexdigest()[:12]
        self.vault[ref] = foldable
        gist = " / ".join(m["content"].split(".")[0][:60] for m in foldable)
        summary = {"role": "system", "content": f"[folded {len(foldable)} turns, ref {ref}] {gist}"}
        earlier_folds = [m for m in head if is_fold(m)]
        self.messages = [*earlier_folds, summary, *self.messages[-self.keep_recent :]]
        return True

    def recall(self, ref: str) -> list[dict[str, str]]:
        """The exact turns behind a fold, when an agent needs the details again."""
        return self.vault[ref]


def is_fold(message: dict[str, str]) -> bool:
    return message["content"].startswith("[folded ")
