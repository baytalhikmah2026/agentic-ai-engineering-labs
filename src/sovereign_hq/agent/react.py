"""The ReAct loop: the model reasons, acts with a tool, observes the result, and repeats."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sovereign_hq.agent.schemas import AgentStep
from sovereign_hq.agent.tools import Tool
from sovereign_hq.llm.client import LLM
from sovereign_hq.llm.structured import StructuredOutputError, generate_structured

SYSTEM_PROMPT = """You are the dispatch assistant of Caravan Logistics.
Answer the user's question by thinking step by step and using tools.

You can use these tools:
{tools}

Reply with one JSON object and nothing else:
- "thought": what you should do next
- "action": the tool name, one of [{names}], or null when you give the final answer
- "action_input": the tool input as a JSON object, {{}} when there is no action
- "final_answer": the answer for the user, or null while you still need a tool

Use a tool before you answer. Every fact in your final answer must come from an observation."""


@dataclass(frozen=True)
class AgentResult:
    answer: str
    steps: int


class ReActAgent:
    """Runs the Thought, Action, Observation cycle until the model gives a final answer."""

    def __init__(
        self,
        llm: LLM,
        tools: dict[str, Tool],
        max_steps: int = 6,
        on_event: Callable[[str, str], None] | None = None,
    ) -> None:
        self.llm = llm
        self.tools = tools
        self.max_steps = max_steps
        self.on_event = on_event or (lambda kind, text: None)

    def system_prompt(self) -> str:
        return SYSTEM_PROMPT.format(
            tools="\n".join(tool.describe() for tool in self.tools.values()),
            names=", ".join(self.tools),
        )

    def run(self, question: str) -> AgentResult:
        messages = [
            {"role": "system", "content": self.system_prompt()},
            {"role": "user", "content": question},
        ]
        for step_number in range(1, self.max_steps + 1):
            try:
                step = generate_structured(
                    self.llm,
                    messages,
                    AgentStep,
                    on_repair=lambda problems: self.on_event("repair", problems),
                )
            except StructuredOutputError as error:
                return AgentResult(f"The agent stopped: {error}", step_number)
            messages.append({"role": "assistant", "content": step.model_dump_json()})
            self.on_event("model", step.model_dump_json(indent=2))
            if step.final_answer is not None:
                return AgentResult(step.final_answer, step_number)
            observation = self.act(step.action or "", step.action_input)
            self.on_event("observation", observation)
            messages.append({"role": "user", "content": f"Observation: {observation}"})
        return AgentResult("I could not finish within the step limit.", self.max_steps)

    def act(self, name: str, args: dict[str, Any]) -> str:
        tool = self.tools.get(name)
        if tool is None:
            return f"Error: unknown tool {name}. Use one of: {', '.join(self.tools)}."
        return tool.run(args)
