"""Human-not-present (HNP) purchases: the agent buys alone, inside limits signed in advance.

AP2 v0.2.0 says that for human-not-present flows "additional fields will be added" to the intent
mandate, and that user_cart_confirmation_required may only be false if the user signed it.
HnpIntentMandate is Caravan's version of those fields.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

from joserfc.jwk import ECKey
from pydantic import BaseModel, Field, ValidationError

from sovereign_hq.commerce.chain import token_hash
from sovereign_hq.commerce.merchant import check_cart
from sovereign_hq.commerce.models import INTENT_MANDATE_DATA_KEY, CartMandate, IntentMandate
from sovereign_hq.commerce.signing import SignatureError, verify


class HnpIntentMandate(IntentMandate):
    """An intent the agent may act on without asking: a time window, a budget and price limits."""

    user_cart_confirmation_required: bool = False
    window_start: str  # ISO 8601: no purchase before this moment (the window ends at intent_expiry)
    max_total: float = Field(gt=0)  # EUR, for one purchase
    budget: float = Field(gt=0)  # EUR, for all purchases under this intent together
    max_purchases: int = Field(ge=1)


class HnpDecision(BaseModel):
    approved: bool
    reasons: list[str]
    spent: float = 0.0
    purchases: int = 0


class HnpGuard:
    """Checked before every unattended purchase. Remembers what each intent has already spent."""

    def __init__(self, ledger: Path) -> None:
        self.ledger = ledger
        self.usage: dict[str, dict[str, float]] = (
            json.loads(ledger.read_text(encoding="utf-8")) if ledger.exists() else {}
        )

    def decide(
        self,
        intent_token: str,
        cart: CartMandate,
        user_key: ECKey,
        merchant_key: ECKey,
        now: datetime | None = None,
    ) -> HnpDecision:
        now = now or datetime.now(UTC)
        try:
            intent = verify(intent_token, user_key, HnpIntentMandate, INTENT_MANDATE_DATA_KEY)
        except SignatureError as error:
            return HnpDecision(approved=False, reasons=[f"intent {error}"])
        except ValidationError:
            return HnpDecision(approved=False, reasons=["intent: not a human-not-present mandate"])
        reasons = []
        if intent.user_cart_confirmation_required:
            reasons.append("intent: Dana asked to confirm every cart herself")
        if now < datetime.fromisoformat(intent.window_start):
            reasons.append("time: the purchase window has not started yet")
        if intent.expired(now):
            reasons.append("time: the purchase window has ended")
        try:
            claims = check_cart(cart, merchant_key, int(now.timestamp()))
            if intent.merchants and claims["iss"] not in intent.merchants:
                reasons.append(f"merchant: {claims['iss']} is not allowed")
        except SignatureError as error:
            reasons.append(f"cart {error}")
        total = cart.contents.payment_request.details.total.amount.value
        used = self.usage.get(token_hash(intent_token), {"spent": 0.0, "purchases": 0})
        if total > intent.max_total:
            reasons.append(f"amount: {total:.2f} EUR is above the {intent.max_total:.2f} EUR limit")
        if used["spent"] + total > intent.budget:
            left = intent.budget - used["spent"]
            reasons.append(f"budget: {total:.2f} EUR needed, only {left:.2f} EUR left")
        if used["purchases"] >= intent.max_purchases:
            reasons.append(f"count: all {intent.max_purchases} purchases are used")
        if reasons:
            return HnpDecision(approved=False, reasons=reasons, **used)
        used = {"spent": used["spent"] + total, "purchases": used["purchases"] + 1}
        self.usage[token_hash(intent_token)] = used
        self.ledger.write_text(json.dumps(self.usage, indent=2), encoding="utf-8")
        return HnpDecision(approved=True, reasons=["within every limit Dana signed"], **used)
