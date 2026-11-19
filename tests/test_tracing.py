"""Tracing: model and tool calls become nested spans, saved locally, linked cause to effect."""

from helpers import FakeLLM, step
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor

from sovereign_hq.agent.tools import build_tools
from sovereign_hq.core.seed import SeedData
from sovereign_hq.ops.tracing import JsonlSpanExporter, TracedLLM, read_spans, traced_tools


def local_tracer(folder):
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(JsonlSpanExporter(folder)))
    return provider.get_tracer("test")


def test_each_model_call_is_a_span_linked_to_the_call_before(tmp_path):
    tracer = local_tracer(tmp_path)
    llm = TracedLLM(FakeLLM([step("look"), step("done", final="ok")]), tracer)
    with tracer.start_as_current_span("agent.dispatcher"):
        llm.chat([{"role": "user", "content": "first"}])
        llm.chat([{"role": "user", "content": "second"}])
    spans = read_spans(tmp_path)
    agent, first, second = spans
    assert agent["name"] == "agent.dispatcher" and first["name"] == second["name"] == "llm.chat"
    assert first["parent_id"] == second["parent_id"] == agent["span_id"]
    assert first["links"] == [] and second["links"] == [first["span_id"]]
    assert second["attributes"]["llm.token_count.total"] == 120
    assert second["attributes"]["input.value"] == "second"


def test_a_tool_call_runs_inside_its_own_span(settings, tmp_path):
    tracer = local_tracer(tmp_path / "spans")
    tools = traced_tools(build_tools(SeedData(settings.data_dir), settings.state_db), tracer)
    result = tools["find_shipment"].run({"shipment_id": "SHP-1003"})
    (span,) = read_spans(tmp_path / "spans")
    assert span["name"] == "tool.find_shipment"
    assert span["attributes"]["openinference.span.kind"] == "TOOL"
    assert span["attributes"]["output.value"] == result and "vaccines" in result
