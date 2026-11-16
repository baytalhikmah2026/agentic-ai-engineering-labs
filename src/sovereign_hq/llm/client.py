"""A small client for the local chat model served by Ollama."""

from dataclasses import dataclass
from typing import Any

from ollama import Client

from sovereign_hq.core.settings import Settings
from sovereign_hq.llm.sampling import PRESETS, SamplingProfile


@dataclass(frozen=True)
class LLMReply:
    """The model's text plus how many tokens it read and wrote."""

    text: str
    prompt_tokens: int
    completion_tokens: int


class LLM:
    """Sends a conversation to the chat model and returns its reply."""

    def __init__(self, settings: Settings, sampling: SamplingProfile | None = None) -> None:
        self.model = settings.chat_model
        self.sampling = sampling or PRESETS[settings.sampling]
        self._client = Client(
            host=str(settings.ollama_host).rstrip("/"), timeout=settings.request_timeout
        )

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        stop: list[str] | None = None,
        options: dict[str, Any] | None = None,
        format: dict[str, Any] | None = None,
    ) -> LLMReply:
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
        return LLMReply(
            text=response.message.content or "",
            prompt_tokens=response.prompt_eval_count or 0,
            completion_tokens=response.eval_count or 0,
        )
