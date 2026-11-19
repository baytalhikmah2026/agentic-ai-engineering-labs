"""OpenTelemetry tracing for the agents: every model call and tool call becomes a span.

Spans go to Arize Phoenix (to look at in the browser) and to a local JSON-lines file per trace
(reports/spans/<trace_id>.jsonl), so later labs can read whole missions back without a server.
"""

import json
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.trace import Link, Span, SpanContext, format_span_id, format_trace_id
from phoenix.otel import OpenInferenceSpanKindValues, SpanAttributes, register

from sovereign_hq.agent.tools import Tool
from sovereign_hq.core.settings import Settings
from sovereign_hq.llm.client import LLMReply

KIND = SpanAttributes.OPENINFERENCE_SPAN_KIND
TRACER_NAME = "sovereign-hq"


class JsonlSpanExporter(SpanExporter):
    """Writes every finished span as one JSON line into <folder>/<trace_id>.jsonl."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        self.folder.mkdir(parents=True, exist_ok=True)
        for span in spans:
            record = span_record(span)
            path = self.folder / f"{record['trace_id']}.jsonl"
            with path.open("a", encoding="utf-8") as file:
                file.write(json.dumps(record) + "\n")
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        return None


def span_record(span: ReadableSpan) -> dict[str, Any]:
    """The parts of a span we keep: who, when, its parent, its links and its attributes."""
    context = span.get_span_context()
    return {
        "trace_id": format_trace_id(context.trace_id),
        "span_id": format_span_id(context.span_id),
        "parent_id": format_span_id(span.parent.span_id) if span.parent else None,
        "name": span.name,
        "start": span.start_time,
        "end": span.end_time,
        "duration_ms": round(((span.end_time or 0) - (span.start_time or 0)) / 1_000_000, 1),
        "status": span.status.status_code.name,
        "attributes": dict(span.attributes or {}),
        "links": [format_span_id(link.context.span_id) for link in span.links],
    }


def make_provider(settings: Settings, phoenix: bool = True) -> TracerProvider:
    """Spans go to Phoenix (if wanted), to LangSmith (if a key is set) and always to local files."""
    if phoenix:
        provider = register(
            endpoint=f"{settings.phoenix_url.rstrip('/')}/v1/traces",
            project_name=settings.phoenix_project,
            batch=True,
            set_global_tracer_provider=False,
            verbose=False,
        )
    else:
        provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(JsonlSpanExporter(settings.spans_dir)))
    key = settings.langsmith_api_key.get_secret_value()
    if key:
        headers = {"x-api-key": key, "Langsmith-Project": settings.langsmith_project}
        exporter = OTLPSpanExporter(endpoint=settings.langsmith_endpoint, headers=headers)
        provider.add_span_processor(BatchSpanProcessor(exporter))
    return provider


class TracedLLM:
    """Wraps the model client: each chat call is an LLM span, linked to the call before it.

    Inside one agent run, the prompt of call N contains the output of call N-1. The span link
    records that cause, so the whole chain of influence can be followed later.
    """

    def __init__(self, llm: Any, tracer: trace.Tracer) -> None:
        self.inner = llm
        self.tracer = tracer
        self.previous: SpanContext | None = None
        self.calls = 0

    @property
    def model(self) -> str:
        return self.inner.model

    @property
    def budget(self) -> Any:
        return self.inner.budget

    def chat(self, messages: list[dict[str, str]], **options: Any) -> LLMReply:
        self.calls += 1
        links = []
        if self.previous is not None:
            links.append(Link(self.previous, {"shq.causal": "prompt_contains_output"}))
        attributes = {
            KIND: OpenInferenceSpanKindValues.LLM.value,
            SpanAttributes.LLM_MODEL_NAME: self.model,
            SpanAttributes.INPUT_VALUE: messages[-1]["content"],
            "gen_ai.operation.name": "chat",
            "gen_ai.request.model": self.model,
            "shq.call_index": self.calls,
            "shq.prompt_messages": len(messages),
        }
        span_kwargs = {"attributes": attributes, "links": links}
        with self.tracer.start_as_current_span("llm.chat", **span_kwargs) as span:
            reply = self.inner.chat(messages, **options)
            span.set_attributes({
                SpanAttributes.OUTPUT_VALUE: reply.text,
                SpanAttributes.LLM_TOKEN_COUNT_PROMPT: reply.prompt_tokens,
                SpanAttributes.LLM_TOKEN_COUNT_COMPLETION: reply.completion_tokens,
                SpanAttributes.LLM_TOKEN_COUNT_TOTAL: reply.prompt_tokens + reply.completion_tokens,
                "gen_ai.usage.input_tokens": reply.prompt_tokens,
                "gen_ai.usage.output_tokens": reply.completion_tokens,
            })
            self.previous = span.get_span_context()
        return reply


def traced_tools(tools: dict[str, Tool], tracer: trace.Tracer) -> dict[str, Tool]:
    """The same tools, each running inside its own TOOL span."""

    def wrap(tool: Tool) -> Callable[[Any], str]:
        def run(args: Any) -> str:
            attributes = {
                KIND: OpenInferenceSpanKindValues.TOOL.value,
                SpanAttributes.TOOL_NAME: tool.name,
                SpanAttributes.INPUT_VALUE: args.model_dump_json(),
            }
            with tracer.start_as_current_span(f"tool.{tool.name}", attributes=attributes) as span:
                result = tool.func(args)
                span.set_attribute(SpanAttributes.OUTPUT_VALUE, result)
                return result

        return run

    return {name: replace(tool, func=wrap(tool)) for name, tool in tools.items()}


@contextmanager
def step_span(tracer: trace.Tracer, name: str, kind: str, text: str) -> Iterator[Span]:
    """A parent span (a mission or one agent's run) that the model and tool calls nest under."""
    attributes = {KIND: kind, SpanAttributes.INPUT_VALUE: text}
    with tracer.start_as_current_span(name, attributes=attributes) as span:
        yield span


def read_spans(folder: Path, trace_id: str | None = None) -> list[dict[str, Any]]:
    """All spans of one trace (the newest trace file when no ID is given), oldest first."""
    if trace_id is None:
        files = sorted(folder.glob("*.jsonl"), key=lambda path: path.stat().st_mtime)
        if not files:
            raise FileNotFoundError(f"No traces in {folder} yet")
        path = files[-1]
    else:
        path = folder / f"{trace_id}.jsonl"
    with path.open(encoding="utf-8") as file:
        spans = [json.loads(line) for line in file if line.strip()]
    return sorted(spans, key=lambda span: span["start"])
