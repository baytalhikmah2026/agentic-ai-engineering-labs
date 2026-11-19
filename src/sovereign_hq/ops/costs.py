"""Cost accounting: every model call is priced and booked to a task and a business unit.

PricedLLM is middleware around the model client. It reads the current task from cost_task(...),
prices the call from agents/prices.yaml, writes task, unit and cost onto the call's span, and
stops a task whose cost goes over the limit (the profitability kill-switch).
"""

import json
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from opentelemetry import trace
from pydantic import BaseModel, Field

from sovereign_hq.llm.budget import BudgetExceeded
from sovereign_hq.llm.client import LLMReply

CURRENT_TASK: ContextVar[tuple[str, str]] = ContextVar(
    "shq_cost_task", default=("untagged", "unassigned")
)


class Price(BaseModel):
    input: float = Field(ge=0)  # US dollars per million prompt tokens
    output: float = Field(ge=0)  # US dollars per million completion tokens


class PriceTable(BaseModel):
    currency: str = "USD"
    models: dict[str, Price]
    default: Price

    def cost(self, model: str, prompt_tokens: int, completion_tokens: int) -> float:
        price = self.models.get(model, self.default)
        return (prompt_tokens * price.input + completion_tokens * price.output) / 1_000_000


def load_prices(path: Path) -> PriceTable:
    return PriceTable.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


class CostLimitExceeded(BudgetExceeded):
    """The kill-switch: one task has cost more than it may."""


@contextmanager
def cost_task(task_id: str, business_unit: str) -> Iterator[None]:
    """Every model call inside this block is booked to this task and business unit."""
    token = CURRENT_TASK.set((task_id, business_unit))
    try:
        yield
    finally:
        CURRENT_TASK.reset(token)


@dataclass
class CostMeter:
    """The running cost of each task, shared by all model clients of one program run."""

    prices: PriceTable
    max_cost_per_task: float = 0.0  # 0 switches the kill-switch off
    spent: dict[str, float] = field(default_factory=lambda: defaultdict(float))


class PricedLLM:
    """Middleware around the model client: price each call, tag its span, stop costly tasks."""

    def __init__(self, llm: Any, meter: CostMeter) -> None:
        self.inner = llm
        self.meter = meter

    @property
    def model(self) -> str:
        return self.inner.model

    @property
    def budget(self) -> Any:
        return self.inner.budget

    def chat(self, messages: list[dict[str, str]], **options: Any) -> LLMReply:
        task_id, business_unit = CURRENT_TASK.get()
        reply = self.inner.chat(messages, **options)
        cost = self.meter.prices.cost(self.model, reply.prompt_tokens, reply.completion_tokens)
        self.meter.spent[task_id] += cost
        trace.get_current_span().set_attributes({
            "shq.task_id": task_id,
            "shq.business_unit": business_unit,
            "shq.cost_usd": round(cost, 8),
        })
        limit = self.meter.max_cost_per_task
        if limit and self.meter.spent[task_id] > limit:
            raise CostLimitExceeded(
                f"Cost stop: task {task_id} has cost {self.meter.spent[task_id]:.6f} USD,"
                f" limit {limit:.6f} USD."
            )
        return reply


@dataclass(frozen=True)
class TaskCost:
    task_id: str
    business_unit: str
    calls: int
    tokens: int
    cost: float


def all_spans(folder: Path) -> list[dict[str, Any]]:
    """Every span of every saved trace."""
    spans = []
    for path in sorted(folder.glob("*.jsonl")):
        with path.open(encoding="utf-8") as file:
            spans.extend(json.loads(line) for line in file if line.strip())
    return spans


def task_costs(spans: list[dict[str, Any]]) -> list[TaskCost]:
    """Add up the priced model calls per task, most expensive first."""
    totals: dict[str, dict[str, Any]] = {}
    for span in spans:
        attributes = span["attributes"]
        if span["name"] != "llm.chat" or "shq.task_id" not in attributes:
            continue
        task = totals.setdefault(
            attributes["shq.task_id"],
            {"unit": attributes["shq.business_unit"], "calls": 0, "tokens": 0, "cost": 0.0},
        )
        task["calls"] += 1
        task["tokens"] += attributes.get("llm.token_count.total", 0)
        task["cost"] += attributes["shq.cost_usd"]
    rows = [
        TaskCost(task_id, task["unit"], task["calls"], task["tokens"], task["cost"])
        for task_id, task in totals.items()
    ]
    return sorted(rows, key=lambda row: (-row.cost, row.task_id))


@dataclass(frozen=True)
class UnitReturn:
    business_unit: str
    ai_cost: float
    value: float

    @property
    def roi(self) -> float | None:
        """Return on investment: (value - cost) / cost. None when there is no value data."""
        if self.value == 0 or self.ai_cost == 0:
            return None
        return (self.value - self.ai_cost) / self.ai_cost


def captured_value(ledger: Path, margin: float, usd_per_eur: float) -> float:
    """What the captured bookings of the Lab 53 ledger earn us, in US dollars."""
    if not ledger.exists():
        return 0.0
    payments = json.loads(ledger.read_text(encoding="utf-8")).values()
    euros = sum(payment["amount"] for payment in payments if payment["state"] == "captured")
    return euros * margin * usd_per_eur


def unit_returns(tasks: list[TaskCost], value_by_unit: dict[str, float]) -> list[UnitReturn]:
    """Join the AI cost of each business unit with the value it earned."""
    costs: dict[str, float] = defaultdict(float)
    for task in tasks:
        costs[task.business_unit] += task.cost
    units = sorted(set(costs) | set(value_by_unit))
    return [UnitReturn(unit, costs[unit], value_by_unit.get(unit, 0.0)) for unit in units]
