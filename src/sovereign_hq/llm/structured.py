"""Structured output: make the model answer in JSON that matches a Pydantic model."""

from collections.abc import Callable

from pydantic import BaseModel, ValidationError

from sovereign_hq.llm.client import LLM


class StructuredOutputError(RuntimeError):
    """The model did not produce valid JSON for the schema, even after repairs."""


def describe_errors(error: ValidationError) -> str:
    """Summarise validation errors in one line the model can act on."""
    parts = []
    for problem in error.errors()[:3]:
        field = ".".join(str(part) for part in problem["loc"]) or "object"
        parts.append(f"{field}: {problem['msg']}")
    return "; ".join(parts)


def generate_structured[M: BaseModel](
    llm: LLM,
    messages: list[dict[str, str]],
    schema: type[M],
    *,
    repairs: int = 1,
    on_repair: Callable[[str], None] | None = None,
) -> M:
    """Ask for JSON in the shape of `schema`; send validation errors back for repair."""
    conversation = list(messages)
    problems = ""
    for _attempt in range(repairs + 1):
        reply = llm.chat(conversation, format=schema.model_json_schema())
        try:
            return schema.model_validate_json(reply.text)
        except ValidationError as error:
            problems = describe_errors(error)
            if on_repair:
                on_repair(problems)
            conversation += [
                {"role": "assistant", "content": reply.text},
                {
                    "role": "user",
                    "content": f"Your JSON is not valid: {problems}. "
                    "Reply again with the corrected JSON object only.",
                },
            ]
    raise StructuredOutputError(f"No valid {schema.__name__} after {repairs + 1} tries: {problems}")
