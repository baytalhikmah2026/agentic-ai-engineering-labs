"""Try-heal-retry: when a job crashes, a healer agent patches it and the sandbox tries the patch.

The decorator keeps a deep copy of the state from before the first try. Every healed version
starts from that same copy, so whatever the crashed run half-changed never leaks into the next try.
"""

import copy
import functools
import inspect
import textwrap
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from sovereign_hq.healing.sandbox import SandboxResult
from sovereign_hq.llm.structured import generate_structured

HEALER_SYSTEM = (
    "You are a careful Python engineer at Caravan Logistics. You get a function that crashed and "
    "its traceback. Return the whole corrected function with the same name and argument, using "
    "only the Python standard library. Change as little as possible and keep the result format."
)
Runner = Callable[[str, str, dict[str, Any]], SandboxResult]
Job = Callable[[dict[str, Any]], dict[str, Any]]


class Patch(BaseModel):
    explanation: str = Field(max_length=300)
    code: str


@dataclass(frozen=True)
class Attempt:
    number: int  # 0 = the original code
    code: str
    error: str  # empty when this try worked
    explanation: str = ""


@dataclass
class HealReport:
    ok: bool
    output: dict[str, Any] | None
    attempts: list[Attempt] = field(default_factory=list)

    @property
    def heals(self) -> int:
        return len(self.attempts) - 1


class HealingFailed(RuntimeError):
    """The job still failed after every allowed heal."""

    def __init__(self, report: HealReport) -> None:
        super().__init__(f"Still failing after {report.heals} heal(s)")
        self.report = report


def short_traceback(error: str, lines: int = 12) -> str:
    """The end of a traceback is where the cause is; long ones are cut from the top."""
    return "\n".join(error.strip().splitlines()[-lines:])


def clean_code(text: str) -> str:
    """The patch as plain code: Markdown fences removed, one newline at the end."""
    lines = [line for line in text.strip().splitlines() if not line.startswith("```")]
    return "\n".join(lines) + "\n"


def function_source(func: Job) -> str:
    """The function's own code, without decorator lines above the `def`."""
    lines = textwrap.dedent(inspect.getsource(func)).splitlines()
    start = next(number for number, line in enumerate(lines) if line.startswith("def "))
    return "\n".join(lines[start:]) + "\n"


class Healer:
    """The healer agent: reads the crashed code and its traceback, writes a patch."""

    def __init__(self, llm: Any) -> None:
        self.llm = llm

    def patch(self, code: str, error: str, state: dict[str, Any]) -> Patch:
        question = (
            f"This function crashed:\n```python\n{code}```\n"
            f"Traceback (last lines):\n{short_traceback(error)}\n"
            f"The state it receives has these keys: {', '.join(sorted(state))}.\n"
            "Return the corrected function."
        )
        messages = [
            {"role": "system", "content": HEALER_SYSTEM},
            {"role": "user", "content": question},
        ]
        return generate_structured(self.llm, messages, Patch)


def heal_loop(
    run: Runner,
    healer: Healer,
    code: str,
    entry: str,
    state: dict[str, Any],
    error: str,
    max_heals: int = 2,
) -> HealReport:
    """Patch, try in the sandbox, repeat: at most `max_heals` patches, all from the same state."""
    report = HealReport(False, None, [Attempt(0, code, error)])
    for number in range(1, max_heals + 1):
        patch = healer.patch(code, error, state)
        code = clean_code(patch.code)
        result = run(code, entry, copy.deepcopy(state))
        report.attempts.append(Attempt(number, code, result.error, patch.explanation))
        if result.ok:
            report.ok, report.output = True, result.output
            return report
        error = result.error
    return report


def self_healing(
    run: Runner,
    healer: Healer,
    max_heals: int = 2,
    on_heal: Callable[[HealReport], None] | None = None,
) -> Callable[[Job], Job]:
    """Decorator: run the job; if it crashes, heal it in the sandbox from the saved state."""

    def decorate(func: Job) -> Job:
        @functools.wraps(func)
        def wrapper(state: dict[str, Any]) -> dict[str, Any]:
            saved = copy.deepcopy(state)  # the state as it was before anything ran
            try:
                return func(state)
            except Exception:
                error = traceback.format_exc()
            report = heal_loop(
                run, healer, function_source(func), func.__name__, saved, error, max_heals
            )
            if on_heal:
                on_heal(report)
            if not report.ok:
                raise HealingFailed(report)
            return report.output or {}

        return wrapper

    return decorate
