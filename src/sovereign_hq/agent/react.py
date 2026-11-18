"""The ReAct loop: the model reasons, acts with a tool, observes the result, and repeats."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from sovereign_hq.agent.approvals import Approval, ApprovalStore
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
    status: Literal["done", "awaiting_approval"] = "done"
    approval_id: str | None = None


class ReActAgent:
    """Runs the Thought, Action, Observation cycle for one agent profile."""

    def __init__(
        self,
        llm: LLM,
        tools: dict[str, Tool],
        profile: AgentProfile,
        max_steps: int = 8,
        on_event: Callable[[str, str], None] | None = None,
        approvals: ApprovalStore | None = None,
        memory: Callable[[], str] | None = None,
        compress: Callable[[str, str], str] | None = None,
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
        self.approvals = approvals
        self.memory = memory
        self.compress = compress

    def system_prompt(self) -> str:
        """Fixed instructions first, then the current core memory (read fresh every time)."""
        core = self.memory() if self.memory is not None else ""
        return build_system_prompt(self.profile, self.tools.values(), core)

    def run(self, question: str, history: list[dict[str, str]] | None = None) -> AgentResult:
        """Answer a question; earlier messages of the conversation come before it."""
        messages = [
            {"role": "system", "content": self.system_prompt()},
            *(history or []),
            {"role": "user", "content": question},
        ]
        return self._loop(messages, steps_done=0)

    def resume(self, approval: Approval) -> AgentResult:
        """Continue a frozen run after a human approved or rejected its action."""
        if approval.status == "pending":
            raise ValueError(f"Approval {approval.approval_id} has no decision yet")
        if approval.status == "approved":
            result = self.act(approval.action, approval.action_input)
            observation = f"A human approved {approval.action}. Result: {result}"
        else:
            observation = (
                f"A human rejected {approval.action}: {approval.reason or 'no reason given'}. "
                "Do not try this action again; tell the user what happened."
            )
        self.on_event("observation", observation)
        messages = [*approval.messages, {"role": "user", "content": f"Observation: {observation}"}]
        return self._loop(messages, steps_done=approval.step)

    def _loop(self, messages: list[dict[str, str]], steps_done: int) -> AgentResult:
        steps = StepGuard(self.max_steps)
        steps.count = steps_done
        loops = LoopGuard()
        goal = next(
            (
                m["content"]
                for m in reversed(messages)
                if m["role"] == "user" and not m["content"].startswith("Observation:")
            ),
            "",
        )
        while True:
            step_number = steps.tick()
            if self.memory is not None:
                messages[0] = {"role": "system", "content": self.system_prompt()}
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
            if warning is None and self.needs_approval(action):
                return self.freeze(action, step.action_input, messages, step_number)
            observation = warning or self.act(action, step.action_input)
            if self.compress is not None:
                observation = self.compress(observation, goal)
            if self.llm.budget is not None:
                observation = f"{observation}\n{self.llm.budget.status_line()}"
            self.on_event("observation", observation)
            messages.append({"role": "user", "content": f"Observation: {observation}"})

    def needs_approval(self, name: str) -> bool:
        return name in self.tools and self.tools[name].requires_approval

    def freeze(
        self, action: str, args: dict[str, Any], messages: list[dict[str, str]], step: int
    ) -> AgentResult:
        """Save the whole run and stop until a human decides."""
        if self.approvals is None:
            raise AgentStopped(f"{action} needs human approval, but no approval desk is set up.")
        approval_id = self.approvals.create(self.profile.name, action, args, messages, step)
        self.on_event("approval", f"{action} {json.dumps(args)} waits for {approval_id}")
        return AgentResult(
            f"Waiting for a human decision on {action} ({approval_id}).",
            step,
            status="awaiting_approval",
            approval_id=approval_id,
        )

    def act(self, name: str, args: dict[str, Any]) -> str:
        if name in self.tools:
            return self.tools[name].run(args)
        if name in self.all_tools:
            return (
                f"Error: {name} is outside your skills as {self.profile.role}. "
                f"Your tools: {', '.join(self.tools)}."
            )
        return f"Error: unknown tool {name}. Use one of: {', '.join(self.tools)}."
