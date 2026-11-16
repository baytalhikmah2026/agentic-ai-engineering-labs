"""Token budgets: count every token of a run and stop the run when the budget is spent."""

from dataclasses import dataclass


class BudgetExceeded(RuntimeError):
    """The run would use, or has used, more tokens than its budget allows."""


def estimate_tokens(messages: list[dict[str, str]]) -> int:
    """Rough estimate before a call: about 4 characters per token, plus 4 per message."""
    characters = sum(len(message["content"]) for message in messages)
    return characters // 4 + 4 * len(messages)


@dataclass
class TokenBudget:
    """A spending limit in tokens for one agent run, with a running total and a cost."""

    max_tokens: int
    price_per_1k: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    calls: int = 0

    @property
    def used(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    @property
    def remaining(self) -> int:
        return max(self.max_tokens - self.used, 0)

    @property
    def cost(self) -> float:
        return self.used / 1000 * self.price_per_1k

    def check_before(self, messages: list[dict[str, str]]) -> None:
        """Kill-switch before the call: refuse a call that would surely break the budget."""
        estimate = estimate_tokens(messages)
        if self.used + estimate > self.max_tokens:
            raise BudgetExceeded(
                f"Budget stop before call {self.calls + 1}: about {estimate} more tokens needed,"
                f" only {self.remaining} of {self.max_tokens} left."
            )

    def record(self, prompt_tokens: int, completion_tokens: int) -> None:
        """Add the real counts reported by the model server; stop if the budget is spent."""
        self.calls += 1
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        if self.used > self.max_tokens:
            raise BudgetExceeded(
                f"Budget stop after call {self.calls}: {self.used} tokens used,"
                f" limit {self.max_tokens}."
            )

    def status_line(self) -> str:
        return f"Budget: {self.remaining} of {self.max_tokens} tokens left."
