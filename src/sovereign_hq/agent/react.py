"""The ReAct loop: the model reasons, acts with a tool, observes the result, and repeats."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sovereign_hq.agent.tools import Tool
from sovereign_hq.llm.client import LLM

SYSTEM_PROMPT = """You are the dispatch assistant of Caravan Logistics.
Answer the user's question by thinking step by step and using tools.

You can use these tools:
{tools}

Always reply in exactly this format:
Thought: what you should do next
Action: the tool name, one of [{names}]
Action Input: the tool input as one JSON object

When you know the answer, reply instead:
Thought: I now know the answer
Final Answer: the answer for the user

Never write an Observation yourself. The system gives it to you."""

ACTION_RE = re.compile(r"Action:\s*(?P<name>[\w-]+)\s*Action Input:\s*(?P<input>\{.*\})", re.S)
FINAL_RE = re.compile(r"Final Answer:\s*(?P<answer>.+)", re.S)


class ParseError(ValueError):
    """The model's reply does not follow the required format."""


@dataclass(frozen=True)
class Action:
    name: str
    args: dict[str, Any]


@dataclass(frozen=True)
class Final:
    answer: str


@dataclass(frozen=True)
class AgentResult:
    answer: str
    steps: int


def parse_step(text: str) -> Action | Final:
    """Turn the model's text into either a tool action or a final answer."""
    final = FINAL_RE.search(text)
    if final:
        return Final(final["answer"].strip())
    match = ACTION_RE.search(text)
    if match is None:
        raise ParseError("The reply has neither an Action nor a Final Answer.")
    try:
        args = json.loads(match["input"])
    except json.JSONDecodeError as error:
        raise ParseError(f"Action Input is not valid JSON: {error.msg}.") from error
    return Action(match["name"], args)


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
        for step in range(1, self.max_steps + 1):
            reply = self.llm.chat(messages, stop=["Observation:"])
            messages.append({"role": "assistant", "content": reply.text})
            self.on_event("model", reply.text.strip())
            try:
                parsed = parse_step(reply.text)
            except ParseError as error:
                observation = f"Error: {error} Use the required format."
            else:
                if isinstance(parsed, Final):
                    return AgentResult(parsed.answer, step)
                observation = self.act(parsed)
            self.on_event("observation", observation)
            messages.append({"role": "user", "content": f"Observation: {observation}"})
        return AgentResult("I could not finish within the step limit.", self.max_steps)

    def act(self, action: Action) -> str:
        tool = self.tools.get(action.name)
        if tool is None:
            return f"Error: unknown tool {action.name}. Use one of: {', '.join(self.tools)}."
        return tool.run(action.args)
