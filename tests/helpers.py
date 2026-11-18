"""Test helpers: a scripted stand-in for the model and a builder for its replies."""

import json
from typing import Any

from sovereign_hq.llm.client import LLMReply


class FakeLLM:
    """Plays back prepared replies instead of calling Ollama, so tests are fast and exact."""

    def __init__(self, replies: list[dict[str, Any]]) -> None:
        self.replies = [json.dumps(reply) for reply in replies]
        self.calls: list[list[dict[str, str]]] = []
        self.budget = None
        self.model = "fake-model"

    def chat(self, messages: list[dict[str, str]], **_: Any) -> LLMReply:
        self.calls.append(list(messages))
        return LLMReply(text=self.replies.pop(0), prompt_tokens=100, completion_tokens=20)


def step(thought: str, action: str | None = None, final: str | None = None, **args: Any) -> dict:
    """One scripted AgentStep reply."""
    return {"thought": thought, "action": action, "action_input": args, "final_answer": final}
