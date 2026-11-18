"""Reflection gated by a validator: draft, critique yourself, then pass a cold-eye check."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field

from sovereign_hq.core.seed import SeedData
from sovereign_hq.llm.client import LLM
from sovereign_hq.llm.structured import generate_structured

PRICE_TOLERANCE = 0.01  # the quoted total may be off by at most 1%
KEYS = "\nKeys: shipment_id, carrier_id, total_eur, reason."


class Recommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shipment_id: str
    carrier_id: str
    total_eur: float = Field(description="weight_kg times the carrier's rate_eur_per_kg")
    reason: str = Field(min_length=10)


class Critique(BaseModel):
    model_config = ConfigDict(extra="forbid")

    problems: list[str] = Field(description="mistakes in the draft, or [] if it is right")


class Judgement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passed: bool
    reasons: list[str] = Field(description="why it fails, or [] when it passes")


def check_rules(rec: Recommendation, shipment_id: str, seed: SeedData) -> list[str]:
    """The coldest eye of all: plain code comparing the answer with the records."""
    problems = []
    shipment = seed.shipments[shipment_id]
    carrier = seed.carriers.get(rec.carrier_id)
    if rec.shipment_id != shipment_id:
        problems.append(f"The answer is about {rec.shipment_id}, not {shipment_id}.")
    if carrier is None:
        return problems + [f"There is no carrier {rec.carrier_id}."]
    if shipment["temperature_controlled"] == "true" and carrier["temperature_controlled"] != "true":
        problems.append(f"{rec.carrier_id} has no cooling, but the cargo must stay cold.")
    expected = float(shipment["weight_kg"]) * float(carrier["rate_eur_per_kg"])
    if abs(rec.total_eur - expected) > expected * PRICE_TOLERANCE:
        problems.append(f"The total should be about {expected:.2f} EUR, not {rec.total_eur:.2f}.")
    return problems


@dataclass
class Attempt:
    number: int
    recommendation: Recommendation
    self_critique: list[str]
    rule_problems: list[str]
    judge_reasons: list[str]
    passed: bool


@dataclass
class ReflectionResult:
    passed: bool
    final: Recommendation | None
    attempts: list[Attempt] = field(default_factory=list)


class ReflectionLoop:
    """Write, self-critique, revise; then a validator (rules + a second model) gates the result."""

    def __init__(
        self,
        writer: LLM,
        judge: LLM | None,
        seed: SeedData,
        patience: int = 3,
        on_event: Callable[[str, str], None] | None = None,
    ) -> None:
        self.writer = writer
        self.judge = judge
        self.seed = seed
        self.patience = patience
        self.on_event = on_event or (lambda kind, text: None)

    def facts(self, shipment_id: str) -> str:
        shipment = self.seed.shipments[shipment_id]
        carriers = list(self.seed.carriers.values())
        return json.dumps({"shipment": shipment, "carriers": carriers}, indent=2)

    def write(self, shipment_id: str, feedback: list[str]) -> Recommendation:
        prompt = (
            f"Recommend the best carrier for {shipment_id} and compute total_eur.\n"
            f"Facts:\n{self.facts(shipment_id)}"
        )
        if feedback:
            prompt += "\nFix these problems from your last try:\n- " + "\n- ".join(feedback)
        messages = [
            {"role": "system", "content": "You are a careful dispatch planner. Reply with JSON."},
            {"role": "user", "content": prompt + KEYS},
        ]
        return generate_structured(self.writer, messages, Recommendation)

    def critique(self, shipment_id: str, rec: Recommendation) -> list[str]:
        """Double-think: the writer looks at its own draft once more, as a critic."""
        messages = [
            {"role": "system", "content": "You check your own work for mistakes. Reply with JSON."},
            {
                "role": "user",
                "content": f"Facts:\n{self.facts(shipment_id)}\n"
                f"Your draft:\n{rec.model_dump_json()}\n"
                "Is the carrier allowed for this cargo, and is total_eur right? Key: problems.",
            },
        ]
        return generate_structured(self.writer, messages, Critique).problems

    def judge_says(self, shipment_id: str, rec: Recommendation) -> list[str]:
        """The second pass: a different model judges the reason, with fresh eyes."""
        if self.judge is None:
            return []
        messages = [
            {"role": "system", "content": "You are a strict second reviewer. Reply with JSON."},
            {
                "role": "user",
                "content": f"Shipment:\n{json.dumps(self.seed.shipments[shipment_id])}\n"
                f"Recommendation:\n{rec.model_dump_json()}\n"
                "Does the reason make sense for this shipment? Keys: passed, reasons.",
            },
        ]
        verdict = generate_structured(self.judge, messages, Judgement)
        return [] if verdict.passed else verdict.reasons or ["The second reviewer said no."]

    def run(self, shipment_id: str) -> ReflectionResult:
        result = ReflectionResult(passed=False, final=None)
        feedback: list[str] = []
        for number in range(1, self.patience + 1):
            rec = self.write(shipment_id, feedback)
            own = self.critique(shipment_id, rec)
            if own:
                self.on_event("self-critique", "\n".join(own))
                rec = self.write(shipment_id, feedback + own)
            rules = check_rules(rec, shipment_id, self.seed)
            judge = [] if rules else self.judge_says(shipment_id, rec)
            passed = not rules and not judge
            result.attempts.append(Attempt(number, rec, own, rules, judge, passed))
            result.final = rec
            self.on_event("validator", "PASS" if passed else "\n".join(rules + judge))
            if passed:
                result.passed = True
                return result
            feedback = rules + judge
        return result
