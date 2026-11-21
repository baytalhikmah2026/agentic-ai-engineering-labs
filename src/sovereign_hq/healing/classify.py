"""The diagnostic engine: sort failures into classes and send each class to its healing step.

Clear cases are decided by plain rules (an HTTP 429 is a rate limit, a reply whose JSON shape
differs from the saved contract is schema drift, an answer with IDs that are not in the records
is a hallucination). Only the cases no rule recognises go to the model.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from sovereign_hq.llm.structured import generate_structured

FailureClass = Literal[
    "rate_limit", "timeout", "schema_drift", "hallucination", "tool_error", "unknown"
]
ROUTES: dict[str, str] = {
    "rate_limit": "backoff-and-retry",
    "timeout": "retry-later",
    "schema_drift": "update-mapping",
    "hallucination": "regenerate-with-records",
    "tool_error": "heal-code",
    "unknown": "human-review",
}
IDS = re.compile(r"\b(?:SHP-\d{4}|CAR-\d{2})\b")
RATE_LIMIT = ("rate limit", "too many requests", "quota exceeded")
TIMEOUT = ("timed out", "timeout", "deadline exceeded")
CLASSIFIER_SYSTEM = (
    "You sort failures of Caravan Logistics' AI agents into one class: rate_limit, timeout, "
    "schema_drift, hallucination, tool_error or unknown. Use unknown when the text does not say "
    "enough. Give a one-sentence reason."
)


class FailureEvent(BaseModel):
    id: str
    source: str
    message: str
    status_code: int | None = None
    payload: dict[str, Any] | None = None
    answer: str | None = None


class ModelDiagnosis(BaseModel):
    failure_class: FailureClass
    reason: str = Field(max_length=200)
    confidence: float = Field(ge=0, le=1)


@dataclass(frozen=True)
class Diagnosis:
    event_id: str
    failure_class: str
    reason: str
    confidence: float
    decided_by: str  # "rules" or "model"

    @property
    def route(self) -> str:
        """The logic gate: which healing step takes this class."""
        return ROUTES[self.failure_class]


def schema_shape(payload: dict[str, Any], prefix: str = "") -> dict[str, str]:
    """Each field path with the type of its value, for example {"price": "float"}."""
    shape: dict[str, str] = {}
    for key, value in payload.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            shape.update(schema_shape(value, prefix=f"{path}."))
        elif value is None:
            shape[path] = "null"
        else:
            shape[path] = type(value).__name__
    return shape


def schema_drift(expected: dict[str, str], payload: dict[str, Any]) -> list[str]:
    """How a reply differs from the contract: missing, new and changed fields."""
    actual = schema_shape(payload)
    changes = [f"missing {path}" for path in sorted(expected.keys() - actual.keys())]
    changes += [f"new {path}" for path in sorted(actual.keys() - expected.keys())]
    changes += [
        f"{path} {expected[path]} -> {actual[path]}"
        for path in sorted(expected.keys() & actual.keys())
        if expected[path] != actual[path]
    ]
    return changes


def load_contracts(folder: Path) -> dict[str, dict[str, str]]:
    """The saved JSON shape of each source, by source name."""
    contracts = {}
    for path in sorted(folder.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        contracts[data["source"]] = data["shape"]
    return contracts


def classify_by_rules(
    event: FailureEvent, contracts: dict[str, dict[str, str]], known_ids: set[str]
) -> Diagnosis | None:
    """The clear cases, decided without a model. None means: no rule recognises it."""
    text = event.message.lower()

    def found(failure_class: str, reason: str) -> Diagnosis:
        return Diagnosis(event.id, failure_class, reason, 1.0, "rules")

    if event.status_code == 429 or any(words in text for words in RATE_LIMIT):
        return found("rate_limit", "the service asked us to slow down")
    if event.status_code == 504 or any(words in text for words in TIMEOUT):
        return found("timeout", "the service did not answer in time")
    if event.payload is not None and event.source in contracts:
        changes = schema_drift(contracts[event.source], event.payload)
        if changes:
            return found("schema_drift", "; ".join(changes))
    if event.answer:
        invented = sorted(set(IDS.findall(event.answer)) - known_ids)
        if invented:
            return found("hallucination", f"IDs not in the records: {', '.join(invented)}")
    if (event.status_code or 0) >= 500 or "traceback" in text:
        return found("tool_error", "the tool's code crashed")
    return None


def classify_with_model(llm: Any, event: FailureEvent) -> Diagnosis:
    """For the cases no rule knows: the model chooses a class and says why."""
    messages = [
        {"role": "system", "content": CLASSIFIER_SYSTEM},
        {"role": "user", "content": event.model_dump_json(exclude_none=True)},
    ]
    verdict = generate_structured(llm, messages, ModelDiagnosis)
    return Diagnosis(event.id, verdict.failure_class, verdict.reason, verdict.confidence, "model")


def classify(
    event: FailureEvent,
    contracts: dict[str, dict[str, str]],
    known_ids: set[str],
    llm: Any | None = None,
) -> Diagnosis:
    """Rules first; the model only for what the rules leave open (or "unknown" without one)."""
    diagnosis = classify_by_rules(event, contracts, known_ids)
    if diagnosis is not None:
        return diagnosis
    if llm is None:
        return Diagnosis(event.id, "unknown", "no rule matched", 0.0, "rules")
    return classify_with_model(llm, event)


def load_events(path: Path) -> list[FailureEvent]:
    """Failure events from a JSON file holding a list of objects."""
    rows = json.loads(path.read_text(encoding="utf-8"))
    return [FailureEvent.model_validate(row) for row in rows]
