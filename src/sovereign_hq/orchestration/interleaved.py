"""Interleaved planning: think, act once, observe, and re-plan before every next step."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from sovereign_hq.agent.tools import Tool
from sovereign_hq.llm.client import LLM
from sovereign_hq.llm.structured import generate_structured


class PlanStep(BaseModel):
    """The current plan, plus exactly one move: a tool call or the final answer."""

    model_config = ConfigDict(extra="forbid")

    thought: str = Field(min_length=1)
    plan: list[str] = Field(max_length=6, description="the remaining steps, current one first")
    pivot: bool = Field(description="true if the last observation forced a new plan")
    action: str | None = Field(description="tool name, or null with a final_answer")
    action_input: dict[str, Any] = Field(description="tool input, {} without an action")
    final_answer: str | None = Field(description="answer for the user, or null")

    @model_validator(mode="after")
    def one_move(self) -> "PlanStep":
        if (self.action is None) == (self.final_answer is None):
            raise ValueError("give either an action or a final_answer")
        return self


@dataclass
class Cycle:
    plan: list[str]
    pivot: bool
    action: str
    observation: str


@dataclass
class PlanningResult:
    answer: str
    cycles: list[Cycle] = field(default_factory=list)
    pivots: int = 0


def is_failure(observation: str) -> bool:
    return observation.startswith(("Error", "No "))


class InterleavedPlanner:
    """A small state machine: PLAN, ACT, OBSERVE, and back to PLAN after every tool."""

    def __init__(
        self,
        llm: LLM,
        tools: dict[str, Tool],
        max_cycles: int = 6,
        on_event: Callable[[str, str], None] | None = None,
    ) -> None:
        self.llm = llm
        self.tools = tools
        self.max_cycles = max_cycles
        self.on_event = on_event or (lambda kind, text: None)

    def system_prompt(self) -> str:
        tools = "\n".join(tool.describe() for tool in self.tools.values())
        return (
            "You plan and act one step at a time. After EVERY observation, rewrite the plan.\n"
            "If an observation shows the plan cannot work, set pivot to true and make a new plan; "
            "never pretend a failed step succeeded.\n"
            f"Tools:\n{tools}\n"
            "Reply with JSON: thought, plan, pivot, action, action_input, final_answer."
        )

    def decide(self, messages: list[dict[str, str]]) -> PlanStep:
        return generate_structured(self.llm, messages, PlanStep)

    def run(self, goal: str) -> PlanningResult:
        result = PlanningResult(answer="")
        messages = [
            {"role": "system", "content": self.system_prompt()},
            {"role": "user", "content": f"Goal: {goal}"},
        ]
        last_plan: list[str] = []
        for _ in range(self.max_cycles):
            step = self.decide(messages)
            last = result.cycles[-1] if result.cycles else None
            if last and is_failure(last.observation) and not step.pivot and step.plan == last_plan:
                # Optimism guard: the last step failed, yet nothing in the plan changed.
                self.on_event("guard", "The plan ignored a failed step; asking again.")
                messages.append(
                    {
                        "role": "user",
                        "content": f"The last observation was a failure: {last.observation}\n"
                        "Your plan did not change. Re-plan from what is really true now.",
                    }
                )
                step = self.decide(messages)
            result.pivots += step.pivot
            self.on_event("plan", "\n".join(step.plan) + ("\n(PIVOT)" if step.pivot else ""))
            if step.final_answer is not None:
                result.answer = step.final_answer
                return result
            tool = self.tools.get(step.action or "")
            if tool is None:
                observation = f"Error: there is no tool called {step.action}."
            else:
                observation = tool.run(step.action_input)
            self.on_event("observation", observation)
            result.cycles.append(Cycle(step.plan, step.pivot, step.action or "", observation))
            last_plan = step.plan
            messages.append({"role": "assistant", "content": step.model_dump_json()})
            messages.append({"role": "user", "content": f"Observation: {observation}"})
        result.answer = f"Stopped after {self.max_cycles} cycles without a final answer."
        return result
