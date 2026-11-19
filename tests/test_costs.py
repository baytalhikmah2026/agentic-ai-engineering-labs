"""Cost accounting: each call is priced and tagged, the kill-switch stops a costly task."""

import json

import pytest
from helpers import FakeLLM, step
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor

from sovereign_hq.ops.costs import (
    CostLimitExceeded,
    CostMeter,
    Price,
    PricedLLM,
    PriceTable,
    all_spans,
    captured_value,
    cost_task,
    task_costs,
    unit_returns,
)
from sovereign_hq.ops.tracing import JsonlSpanExporter, TracedLLM

PRICES = PriceTable(
    models={"fake-model": Price(input=1.0, output=10.0)}, default=Price(input=0, output=0)
)
HELLO = [{"role": "user", "content": "hello"}]


def test_calls_are_priced_tagged_and_a_costly_task_is_stopped(tmp_path):
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(JsonlSpanExporter(tmp_path)))
    meter = CostMeter(PRICES, max_cost_per_task=0.0005)
    llm = TracedLLM(PricedLLM(FakeLLM([step("a")] * 4), meter), provider.get_tracer("test"))
    with cost_task("quote-SHP-1003-dispatcher", "dispatch"):
        llm.chat(HELLO)  # 100 x 1.0 + 20 x 10.0 per million = 0.0003 USD
        with pytest.raises(CostLimitExceeded, match="quote-SHP-1003-dispatcher"):
            llm.chat(HELLO)  # 0.0006 USD: over the limit
    with cost_task("quote-SHP-1003-customs_clerk", "customs"):
        llm.chat(HELLO)  # another task, its own count
    tasks = task_costs(all_spans(tmp_path))
    assert [(task.task_id, task.calls) for task in tasks] == [
        ("quote-SHP-1003-dispatcher", 2),
        ("quote-SHP-1003-customs_clerk", 1),
    ]
    assert tasks[0].cost == pytest.approx(0.0006) and tasks[0].business_unit == "dispatch"


def test_roi_joins_ai_cost_with_the_captured_bookings(tmp_path):
    ledger = tmp_path / "processor.json"
    payments = {
        "pm-1": {"amount": 1000.0, "state": "captured"},
        "pm-2": {"amount": 500.0, "state": "voided"},
    }
    ledger.write_text(json.dumps(payments), encoding="utf-8")
    value = captured_value(ledger, margin=0.1, usd_per_eur=1.08)
    assert value == pytest.approx(108.0)
    tasks = task_costs([
        {"name": "llm.chat", "attributes": {
            "shq.task_id": "t1", "shq.business_unit": "dispatch", "shq.cost_usd": 0.5,
            "llm.token_count.total": 900}},
        {"name": "llm.chat", "attributes": {
            "shq.task_id": "t2", "shq.business_unit": "customs", "shq.cost_usd": 0.25}},
    ])
    customs, dispatch = unit_returns(tasks, {"dispatch": value})  # sorted by unit name
    assert dispatch.roi == pytest.approx((108.0 - 0.5) / 0.5)
    assert customs.business_unit == "customs" and customs.roi is None
