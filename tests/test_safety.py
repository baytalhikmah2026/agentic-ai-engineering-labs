"""Schemas, retries, budgets and the JSON-RPC rules, without any model."""

import pytest
from pydantic import BaseModel, ValidationError

from sovereign_hq.agent.schemas import AgentStep, ShipmentBrief
from sovereign_hq.core.retry import RetryDepthExceeded, guarded_retry
from sovereign_hq.llm.budget import BudgetExceeded, TokenBudget
from sovereign_hq.protocol.jsonrpc import Dispatcher


def test_agent_step_needs_exactly_one_move():
    with pytest.raises(ValidationError):
        AgentStep(thought="x", action="find_shipment", action_input={}, final_answer="y")
    with pytest.raises(ValidationError):
        AgentStep(thought="x", action="", action_input={}, final_answer=None)


def test_brief_refuses_bad_id():
    with pytest.raises(ValidationError):
        ShipmentBrief(
            shipment_id="1003",
            route="Antwerp to Riyadh",
            cargo="vaccines",
            needs_cooling=True,
            status="awaiting_carrier",
            risk_level="high",
            next_action="Book a cooled carrier.",
        )


def test_retry_stops_at_max_depth():
    calls = []

    @guarded_retry(max_depth=3, base_delay=0, retry_on=(ConnectionError,))
    def flaky() -> None:
        calls.append(1)
        raise ConnectionError("down")

    with pytest.raises(RetryDepthExceeded):
        flaky()
    assert len(calls) == 3


def test_retry_ignores_other_errors():
    calls = []

    @guarded_retry(max_depth=3, base_delay=0, retry_on=(ConnectionError,))
    def broken() -> None:
        calls.append(1)
        raise ValueError("bug")

    with pytest.raises(ValueError):
        broken()
    assert len(calls) == 1


def test_budget_blocks_before_and_after():
    budget = TokenBudget(max_tokens=1000)
    with pytest.raises(BudgetExceeded, match="before call 1"):
        budget.check_before([{"role": "user", "content": "x" * 5000}])
    with pytest.raises(BudgetExceeded, match="after call 1"):
        budget.record(prompt_tokens=900, completion_tokens=200)


class EchoParams(BaseModel):
    text: str


def make_dispatcher() -> Dispatcher:
    dispatcher = Dispatcher()
    dispatcher.register("echo", EchoParams, lambda params: params.text)
    return dispatcher


def test_jsonrpc_batch_and_notification():
    replies = make_dispatcher().handle(
        [
            {"jsonrpc": "2.0", "method": "echo", "params": {"text": "hi"}, "id": 1},
            {"jsonrpc": "2.0", "method": "echo", "params": {}, "id": 2},
            {"jsonrpc": "2.0", "method": "nope", "id": 3},
            {"jsonrpc": "2.0", "method": "echo", "params": {"text": "quiet"}},
        ]
    )
    assert [reply["id"] for reply in replies] == [1, 2, 3]
    assert replies[0]["result"] == "hi"
    assert replies[1]["error"]["code"] == -32602
    assert replies[2]["error"]["code"] == -32601


def test_jsonrpc_parse_error_and_only_notifications():
    dispatcher = make_dispatcher()
    assert dispatcher.handle_text("{broken")["error"]["code"] == -32700
    quiet = {"jsonrpc": "2.0", "method": "echo", "params": {"text": "a"}}
    assert dispatcher.handle([quiet]) is None
