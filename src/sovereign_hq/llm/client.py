"""A small client for the local chat model served by Ollama."""

from dataclasses import dataclass
from typing import Any

import httpx
from ollama import Client

from sovereign_hq.core.retry import guarded_retry
from sovereign_hq.core.settings import Settings
from sovereign_hq.llm.budget import TokenBudget, estimate_tokens
from sovereign_hq.llm.sampling import PRESETS, SamplingProfile

# Errors worth another try: the model server is unreachable or did not answer in time.
TRANSIENT_ERRORS = (ConnectionError, httpx.TimeoutException)


@dataclass(frozen=True)
class LLMReply:
    """The model's text, the tokens counted for it, and how much prompt work was really done."""

    text: str
    prompt_tokens: int
    completion_tokens: int
    evaluated_prompt_tokens: int = 0
    prompt_ms: float = 0.0


class LLM:
    """Sends a conversation to the chat model and returns its reply."""

    def __init__(
        self,
        settings: Settings,
        sampling: SamplingProfile | None = None,
        budget: TokenBudget | None = None,
    ) -> None:
        self.model = settings.chat_model
        self.sampling = sampling or PRESETS[settings.sampling]
        self.budget = budget
        self._client = Client(
            host=str(settings.ollama_host).rstrip("/"), timeout=settings.request_timeout
        )

    @guarded_retry(max_depth=3, base_delay=1.0, retry_on=TRANSIENT_ERRORS)
    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        stop: list[str] | None = None,
        options: dict[str, Any] | None = None,
        format: dict[str, Any] | None = None,
    ) -> LLMReply:
        if self.budget is not None:
            self.budget.check_before(messages)
        call_options = {**self.sampling.to_options(), **(options or {})}
        if stop:
            call_options["stop"] = stop
        response = self._client.chat(
            model=self.model,
            messages=messages,
            think=False,
            format=format,
            options=call_options,
        )
        reply = LLMReply(
            text=response.message.content or "",
            prompt_tokens=max(response.prompt_eval_count or 0, estimate_tokens(messages)),
            completion_tokens=response.eval_count or 0,
            evaluated_prompt_tokens=response.prompt_eval_count or 0,
            prompt_ms=(response.prompt_eval_duration or 0) / 1_000_000,
        )
        if self.budget is not None:
            self.budget.record(reply.prompt_tokens, reply.completion_tokens)
        return reply
