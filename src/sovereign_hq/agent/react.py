"""The ReAct loop: the model reasons, acts with a tool, observes the result, and repeats."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sovereign_hq.agent.guards import AgentStopped, LoopGuard, StepGuard
from sovereign_hq.agent.profiles import AgentProfile
from sovereign_hq.agent.prompts import build_system_prompt
from sovereign_hq.agent.schemas import AgentStep
from sovereign_hq.agent.tools import Tool
from sovereign_hq.llm.client import LLM
from sovereign_hq.llm.structured import StructuredOutputError, generate_structured


@dataclass(frozen=True)
class AgentResult:
    answer: str
    steps: int


class ReActAgent:
    """Runs the Thought, Action, Observation cycle for one agent profile."""

    def __init__(
        self,
        llm: LLM,
        tools: dict[str, Tool],
        profile: AgentProfile,
        max_steps: int = 8,
        on_event: Callable[[str, str], None] | None = None,
    ) -> None:
        unknown = [name for name in profile.allowed_tools if name not in tools]
        if unknown:
            raise ValueError(f"Profile {profile.name} allows unknown tools: {', '.join(unknown)}")
        self.llm = llm
        self.profile = profile
        self.all_tools = tools
        self.tools = {name: tools[name] for name in profile.allowed_tools}
        self.max_steps = max_steps
        self.on_event = on_event or (lambda kind, text: None)

    def system_prompt(self) -> str:
        return build_system_prompt(self.profile, self.tools.values())

    def run(self, question: str) -> AgentResult:
        messages = [
            {"role": "system", "content": self.system_prompt()},
            {"role": "user", "content": question},
        ]
        steps = StepGuard(self.max_steps)
        loops = LoopGuard()
        while True:
            step_number = steps.tick()
            try:
                step = generate_structured(
                    self.llm,
                    messages,
                    AgentStep,
                    on_repair=lambda problems: self.on_event("repair", problems),
                )
            except StructuredOutputError as error:
                raise AgentStopped(str(error)) from error
            messages.append({"role": "assistant", "content": step.model_dump_json()})
            self.on_event("model", step.model_dump_json(indent=2))
            if step.final_answer is not None:
                return AgentResult(step.final_answer, step_number)
            action = step.action or ""
            warning = loops.check(action, step.action_input)
            observation = warning or self.act(action, step.action_input)
            self.on_event("observation", observation)
            messages.append({"role": "user", "content": f"Observation: {observation}"})

    def act(self, name: str, args: dict[str, Any]) -> str:
        if name in self.tools:
            return self.tools[name].run(args)
        if name in self.all_tools:
            return (
                f"Error: {name} is outside your skills as {self.profile.role}. "
                f"Your tools: {', '.join(self.tools)}."
            )
        return f"Error: unknown tool {name}. Use one of: {', '.join(self.tools)}."
