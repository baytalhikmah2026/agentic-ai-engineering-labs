"""Payment mandates: a valid one is authorised once and follows the allowed steps only."""

import pytest

from sovereign_hq.commerce.merchant import build_cart
from sovereign_hq.commerce.payments import MockProcessor, PaymentError, build_payment_mandate
from sovereign_hq.commerce.signing import party_key, public_part

ORDER = {"REEFER-PALLET-RTM-MIL": 12, "CUSTOMS-DOCS-EU": 1}


def setup(tmp_path):
    dana, nordfreight = party_key(tmp_path, "dana"), party_key(tmp_path, "nordfreight")
    cart = build_cart(ORDER, nordfreight)
    mandate = build_payment_mandate(cart, dana, "dana")
    processor = MockProcessor(tmp_path / "processor.json")
    return cart, mandate, processor, public_part(dana), public_part(nordfreight)


def test_authorize_capture_refund_and_forbidden_steps(tmp_path):
    cart, mandate, processor, dana, nordfreight = setup(tmp_path)
    payment = processor.authorize(mandate, cart, dana, nordfreight)
    assert (payment["state"], payment["amount"]) == ("authorized", 1775.0)
    payment_id = mandate.payment_mandate_contents.payment_mandate_id
    with pytest.raises(PaymentError, match="cannot refund a payment that is authorized"):
        processor.step(payment_id, "refund")
    processor.step(payment_id, "capture")
    assert processor.step(payment_id, "refund")["state"] == "refunded"
    again = MockProcessor(tmp_path / "processor.json").payments[payment_id]
    assert [state for state, _ in again["history"]] == ["authorized", "captured", "refunded"]


def test_changed_unsigned_or_repeated_payments_are_refused(tmp_path):
    cart, mandate, processor, dana, nordfreight = setup(tmp_path)
    bigger = mandate.model_copy(deep=True)
    bigger.payment_mandate_contents.payment_details_total.amount.value = 2775.0
    with pytest.raises(PaymentError) as refused:
        processor.authorize(bigger, cart, dana, nordfreight)
    assert refused.value.reasons == [
        "user: the signed contents differ from this mandate",
        "amount: the payment total differs from the cart total",
    ]
    unsigned = mandate.model_copy(update={"user_authorization": None})
    with pytest.raises(PaymentError, match="user signature"):
        processor.authorize(unsigned, cart, dana, nordfreight)
    processor.authorize(mandate, cart, dana, nordfreight)
    with pytest.raises(PaymentError, match="duplicate"):
        processor.authorize(mandate, cart, dana, nordfreight)
