"""Guards that stop an agent from running forever or repeating itself."""

import json
from collections import Counter
from typing import Any


class AgentStopped(RuntimeError):
    """The agent was stopped before it could give a final answer."""


class StepLimitExceeded(AgentStopped):
    """The agent used all its steps without a final answer."""


class LoopDetected(AgentStopped):
    """The agent repeated the same action with the same input too often."""


class StepGuard:
    """Counts steps and stops the run after `max_steps`."""

    def __init__(self, max_steps: int) -> None:
        self.max_steps = max_steps
        self.count = 0

    def tick(self) -> int:
        self.count += 1
        if self.count > self.max_steps:
            raise StepLimitExceeded(
                f"Stopped after {self.max_steps} step(s) without a final answer."
            )
        return self.count


class LoopGuard:
    """Warns on the first repeat of an identical action and stops on the next one."""

    def __init__(self, max_repeats: int = 2) -> None:
        self.max_repeats = max_repeats
        self.seen: Counter[str] = Counter()

    def check(self, action: str, args: dict[str, Any]) -> str | None:
        key = f"{action} {json.dumps(args, sort_keys=True)}"
        self.seen[key] += 1
        if self.seen[key] > self.max_repeats:
            raise LoopDetected(f"Stopped: {action} was called {self.seen[key]} times with {args}.")
        if self.seen[key] > 1:
            return (
                f"You already called {action} with this input; its result is above. "
                "Use that result, choose a different action, or give the final answer."
            )
        return None
