"""AP2 v0.2.0 data types as Pydantic models. Field names follow the official specification."""

from datetime import UTC, datetime

from pydantic import BaseModel, Field

# The spec's names for each kind of mandate; we also use them as the JWS "typ" header
INTENT_MANDATE_DATA_KEY = "ap2.mandates.IntentMandate"
CART_MANDATE_DATA_KEY = "ap2.mandates.CartMandate"
PAYMENT_MANDATE_DATA_KEY = "ap2.mandates.PaymentMandate"


class IntentMandate(BaseModel):
    """The user's purchase intent, in their own words, with the limits the agent must respect."""

    user_cart_confirmation_required: bool = True
    natural_language_description: str = Field(min_length=3)
    merchants: list[str] | None = None  # None: any suitable merchant
    skus: list[str] | None = None  # None: any product
    requires_refundability: bool | None = False
    intent_expiry: str  # ISO 8601, for example 2026-11-20T09:00:00+00:00

    def expired(self, now: datetime | None = None) -> bool:
        return (now or datetime.now(UTC)) >= datetime.fromisoformat(self.intent_expiry)
