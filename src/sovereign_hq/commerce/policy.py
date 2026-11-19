"""The policy enforcement point (PEP): every agent payment passes here first.

Hard rules can only block. Then an explainable risk score decides: allow, review (ask a human)
or block. Every decision lists its reasons, so nobody has to guess why.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, Self

import yaml
from pydantic import BaseModel, Field


class PaymentPolicy(BaseModel):
    allowed_merchants: list[str]
    allowed_currencies: list[str]
    block_above: float = Field(gt=0)
    review_from_score: int = Field(ge=0, le=100)
    block_from_score: int = Field(ge=0, le=100)

    @classmethod
    def load(cls, path: Path = Path("infra/commerce/payment_policy.yaml")) -> Self:
        return cls.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


class PaymentContext(BaseModel):
    """What the PEP knows about one payment, gathered before it decides."""

    merchant: str
    amount: float
    currency: str
    chain_problems: list[str] = Field(default_factory=list)  # from verify_chain (Lab 54)
    human_present: bool = True
    merchant_seen_before: bool = False
    payments_last_hour: int = 0
    hour_utc: int = Field(default=12, ge=0, le=23)


class Decision(BaseModel):
    outcome: Literal["allow", "review", "block"]
    score: int
    reasons: list[str]


def risk_factors(ctx: PaymentContext) -> list[tuple[str, int]]:
    """Each factor adds points. Simple, visible weights that a finance team can argue about."""
    factors = []
    if not ctx.merchant_seen_before:
        factors.append(("first payment to this merchant", 25))
    if ctx.amount > 3000:
        factors.append(("amount above 3000", 40))
    elif ctx.amount > 1500:
        factors.append(("amount above 1500", 20))
    if not ctx.human_present:
        factors.append(("nobody is present to confirm", 15))
    if not 6 <= ctx.hour_utc < 22:
        factors.append(("outside 06:00-22:00 UTC", 10))
    if ctx.payments_last_hour >= 3:
        factors.append(("3 or more payments in the last hour", 25))
    return factors


def decide(ctx: PaymentContext, policy: PaymentPolicy) -> Decision:
    hard = [f"chain: {problem}" for problem in ctx.chain_problems]
    if ctx.merchant not in policy.allowed_merchants:
        hard.append(f"merchant: {ctx.merchant} is not on the allowed list")
    if ctx.currency not in policy.allowed_currencies:
        hard.append(f"currency: {ctx.currency} is not allowed")
    if ctx.amount > policy.block_above:
        hard.append(f"amount: above the hard limit of {policy.block_above:.2f}")
    factors = risk_factors(ctx)
    score = min(100, sum(points for _, points in factors))
    reasons = hard + [f"risk +{points}: {name}" for name, points in factors]
    if hard or score >= policy.block_from_score:
        outcome = "block"
    elif score >= policy.review_from_score:
        outcome = "review"
    else:
        outcome = "allow"
    return Decision(outcome=outcome, score=score, reasons=reasons or ["no risk factors"])


def history_facts(
    payments: dict[str, dict[str, Any]], merchant: str, now: datetime | None = None
) -> tuple[bool, int]:
    """From the processor's ledger (Lab 53): merchant seen before? Payments in the last hour?"""
    now = now or datetime.now(UTC)
    seen = any(p["merchant"] == merchant for p in payments.values())
    recent = sum(
        1
        for p in payments.values()
        if p["history"] and now - datetime.fromisoformat(p["history"][0][1]) < timedelta(hours=1)
    )
    return seen, recent
