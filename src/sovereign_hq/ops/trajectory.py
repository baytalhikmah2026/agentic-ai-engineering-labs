"""Trajectories: the spans of one agent run turned into readable steps, with pivotal moments.

Each model call is one step (thought, action, input, final answer). The tool span that ran the
action gives the step its observation. Tags mark the moments that changed the course of a run.
"""

import difflib
import json
from dataclasses import dataclass, field
from typing import Any

REPAIR = "repair"  # the model's reply was not valid JSON and had to be asked again
SETBACK = "setback"  # the tool answered with an error or "No ..."
PIVOT = "pivot"  # the first new action after a setback: the agent changed course
REPEAT = "repeat"  # the same action with the same input as the step before
DECISION = "decision"  # the final answer


@dataclass
class Step:
    number: int
    thought: str
    action: str | None
    action_input: dict[str, Any]
    final_answer: str | None
    tokens: int
    observation: str | None = None
    tags: list[str] = field(default_factory=list)

    @property
    def signature(self) -> str:
        """What the step did, in one word: the action name, "answer" or "repair"."""
        if REPAIR in self.tags:
            return REPAIR
        return "answer" if self.final_answer is not None else (self.action or "none")


@dataclass(frozen=True)
class AgentRun:
    name: str
    shipment_id: str
    steps: list[Step]


def parse_step(number: int, span: dict[str, Any]) -> Step:
    """One llm.chat span as a step; a reply that is not an agent step becomes a repair step."""
    attributes = span["attributes"]
    tokens = attributes.get("llm.token_count.total", 0)
    try:
        reply = json.loads(attributes.get("output.value", ""))
        return Step(
            number,
            reply["thought"],
            reply["action"],
            reply["action_input"] or {},
            reply["final_answer"],
            tokens,
        )
    except (json.JSONDecodeError, KeyError, TypeError):
        return Step(number, "(reply was not a valid step)", None, {}, None, tokens, tags=[REPAIR])


def is_failure(observation: str) -> bool:
    return observation.startswith(("Error", "No "))


def tag(steps: list[Step]) -> list[Step]:
    """Mark setbacks, pivots, repeats and the decision."""
    after_setback = False
    previous: Step | None = None
    for current in steps:
        if current.final_answer is not None:
            current.tags.append(DECISION)
        if previous is not None and current.action and REPAIR not in current.tags:
            same = (current.action, current.action_input) == (
                previous.action,
                previous.action_input,
            )
            if same:
                current.tags.append(REPEAT)
            elif after_setback:
                current.tags.append(PIVOT)
                after_setback = False
        if current.observation is not None and is_failure(current.observation):
            current.tags.append(SETBACK)
            after_setback = True
        if REPAIR not in current.tags:
            previous = current
    return steps


def agent_runs(spans: list[dict[str, Any]]) -> list[AgentRun]:
    """Every agent run of a trace, in order, with its steps and observations."""
    runs = []
    for run_span in (span for span in spans if span["name"].startswith("agent.")):
        children = [span for span in spans if span["parent_id"] == run_span["span_id"]]
        steps: list[Step] = []
        for child in children:  # spans are sorted by start time
            if child["name"] == "llm.chat":
                steps.append(parse_step(len(steps) + 1, child))
            elif child["name"].startswith("tool.") and steps:
                steps[-1].observation = child["attributes"].get("output.value", "")
        shipment = run_span["attributes"].get("shq.shipment_id", "")
        runs.append(AgentRun(run_span["name"], shipment, tag(steps)))
    return runs


@dataclass(frozen=True)
class Difference:
    first_divergence: int | None  # step number in run A where the runs first differ
    rows: list[tuple[str, str, str]]  # (what happened, step(s) in A, step(s) in B)


def compare(a: AgentRun, b: AgentRun) -> Difference:
    """Line up two runs by what each step did and show where and how they part ways."""
    left = [step.signature for step in a.steps]
    right = [step.signature for step in b.steps]
    rows: list[tuple[str, str, str]] = []
    first: int | None = None
    matcher = difflib.SequenceMatcher(a=left, b=right, autojunk=False)
    for op, a1, a2, b1, b2 in matcher.get_opcodes():
        if op != "equal" and first is None:
            first = a1 + 1
        rows.append((op, " ".join(left[a1:a2]) or "-", " ".join(right[b1:b2]) or "-"))
    return Difference(first, rows)
