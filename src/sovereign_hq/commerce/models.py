"""AP2 v0.2.0 data types as Pydantic models. Field names follow the official specification."""

from datetime import UTC, datetime
from typing import Any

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


class PaymentCurrencyAmount(BaseModel):
    """An amount of money (W3C Payment Request). Test money only in this course."""

    currency: str = Field(pattern=r"^[A-Z]{3}$")  # ISO 4217, for example EUR
    value: float = Field(ge=0)


class PaymentItem(BaseModel):
    label: str
    amount: PaymentCurrencyAmount
    pending: bool | None = None
    refund_period: int = 30  # days


class PaymentMethodData(BaseModel):
    supported_methods: str  # for example "https://caravan.example/pay" or "CARD"
    data: dict[str, Any] | None = None


class PaymentDetailsInit(BaseModel):
    id: str
    display_items: list[PaymentItem]
    total: PaymentItem


class PaymentRequest(BaseModel):
    """The W3C PaymentRequest inside a cart: items, total and accepted payment methods."""

    method_data: list[PaymentMethodData]
    details: PaymentDetailsInit


class CartContents(BaseModel):
    """The exact offer. The merchant signs this to create a cart mandate."""

    id: str
    user_cart_confirmation_required: bool
    payment_request: PaymentRequest
    cart_expiry: str  # ISO 8601
    merchant_name: str


class CartMandate(BaseModel):
    """A cart whose contents the merchant has signed: items and price are fixed for a while."""

    contents: CartContents
    merchant_authorization: str | None = None  # a JWT with cart_hash, signed by the merchant


class PaymentResponse(BaseModel):
    """Which payment method the user chose for this request (W3C PaymentResponse)."""

    request_id: str
    method_name: str
    details: dict[str, Any] | None = None
    payer_name: str | None = None


class PaymentMandateContents(BaseModel):
    payment_mandate_id: str
    payment_details_id: str  # the id of the cart's payment request
    payment_details_total: PaymentItem
    payment_response: PaymentResponse
    merchant_agent: str
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class PaymentMandate(BaseModel):
    """The user's authorisation of one payment, for the payments world (processor, bank)."""

    payment_mandate_contents: PaymentMandateContents
    user_authorization: str | None = None  # the user's signature over the contents
