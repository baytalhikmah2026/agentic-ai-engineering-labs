"""Payment mandates and a mock payment processor: authorise, then capture, void or refund.

Test money only: the processor is a JSON ledger on your disk, not a bank.
"""

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from joserfc.jwk import ECKey

from sovereign_hq.commerce.merchant import MERCHANT, check_cart
from sovereign_hq.commerce.models import (
    PAYMENT_MANDATE_DATA_KEY,
    CartMandate,
    PaymentMandate,
    PaymentMandateContents,
    PaymentResponse,
)
from sovereign_hq.commerce.signing import SignatureError, sign, verify

# Which step may follow which state: (from, to)
STEPS = {
    "capture": ("authorized", "captured"),
    "void": ("authorized", "voided"),
    "refund": ("captured", "refunded"),
}


class PaymentError(RuntimeError):
    def __init__(self, reasons: list[str]) -> None:
        super().__init__("; ".join(reasons))
        self.reasons = reasons


def build_payment_mandate(cart: CartMandate, user_key: ECKey, user: str) -> PaymentMandate:
    """The user authorises paying this cart's exact total with their test account."""
    details = cart.contents.payment_request.details
    contents = PaymentMandateContents(
        payment_mandate_id=f"pm-{uuid.uuid4().hex[:8]}",
        payment_details_id=details.id,
        payment_details_total=details.total.model_copy(deep=True),  # its own copy, not the cart's
        payment_response=PaymentResponse(
            request_id=details.id,
            method_name=cart.contents.payment_request.method_data[0].supported_methods,
            details={"account": "caravan-test-account"},
            payer_name="Caravan Logistics",
        ),
        merchant_agent=MERCHANT,
    )
    authorization = sign(contents, user_key, user, PAYMENT_MANDATE_DATA_KEY)
    return PaymentMandate(payment_mandate_contents=contents, user_authorization=authorization)


class MockProcessor:
    """A tiny payment processor. Every payment remembers its full history."""

    def __init__(self, ledger: Path) -> None:
        self.ledger = ledger
        self.payments: dict[str, dict[str, Any]] = (
            json.loads(ledger.read_text(encoding="utf-8")) if ledger.exists() else {}
        )

    def _record(self, payment: dict[str, Any], state: str) -> None:
        payment["state"] = state
        payment["history"].append([state, datetime.now(UTC).isoformat(timespec="seconds")])
        self.ledger.write_text(json.dumps(self.payments, indent=2), encoding="utf-8")

    def authorize(
        self, mandate: PaymentMandate, cart: CartMandate, user_key: ECKey, merchant_key: ECKey
    ) -> dict[str, Any]:
        """Check the user's signature, the merchant's cart and that both describe one payment."""
        contents = mandate.payment_mandate_contents
        reasons = []
        try:
            token = mandate.user_authorization or ""
            signed = verify(token, user_key, PaymentMandateContents, PAYMENT_MANDATE_DATA_KEY)
            if signed != contents:
                reasons.append("user: the signed contents differ from this mandate")
        except SignatureError as error:
            reasons.append(f"user {error}")
        try:
            check_cart(cart, merchant_key)
        except SignatureError as error:
            reasons.append(str(error))
        details = cart.contents.payment_request.details
        if contents.payment_details_id != details.id:
            reasons.append("cart: the payment is for another order")
        if contents.payment_details_total != details.total:
            reasons.append("amount: the payment total differs from the cart total")
        if contents.payment_mandate_id in self.payments:
            reasons.append("duplicate: this payment mandate was already used")
        if reasons:
            raise PaymentError(reasons)
        amount = contents.payment_details_total.amount
        payment = {
            "order": details.id,
            "merchant": contents.merchant_agent,
            "amount": amount.value,
            "currency": amount.currency,
            "history": [],
        }
        self.payments[contents.payment_mandate_id] = payment
        self._record(payment, "authorized")
        return payment

    def step(self, payment_id: str, action: str) -> dict[str, Any]:
        """Move a payment on: capture or void an authorisation, refund a capture."""
        payment = self.payments.get(payment_id)
        if payment is None:
            raise PaymentError([f"unknown payment {payment_id}"])
        before, after = STEPS[action]
        if payment["state"] != before:
            raise PaymentError([f"cannot {action} a payment that is {payment['state']}"])
        self._record(payment, after)
        return payment
