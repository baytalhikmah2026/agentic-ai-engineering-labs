"""Mandate chains: intact chains verify; a swapped cart or another intent breaks a link."""

from datetime import UTC, datetime, timedelta

from sovereign_hq.commerce.chain import build_chain, verify_chain
from sovereign_hq.commerce.merchant import build_cart
from sovereign_hq.commerce.models import INTENT_MANDATE_DATA_KEY, IntentMandate
from sovereign_hq.commerce.signing import party_key, public_part, sign

ORDER = {"REEFER-PALLET-RTM-MIL": 12, "CUSTOMS-DOCS-EU": 1}


def signed_intent(key, text="12 refrigerated pallet slots, at most 2000 EUR"):
    expiry = (datetime.now(UTC) + timedelta(hours=24)).isoformat(timespec="seconds")
    intent = IntentMandate(
        natural_language_description=text, merchants=["nordfreight"], intent_expiry=expiry
    )
    return sign(intent, key, "dana", INTENT_MANDATE_DATA_KEY)


def setup(tmp_path):
    dana, nordfreight = party_key(tmp_path, "dana"), party_key(tmp_path, "nordfreight")
    chain = build_chain(signed_intent(dana), build_cart(ORDER, nordfreight), dana, "dana")
    return chain, dana, nordfreight


def test_an_intact_chain_verifies_now_and_at_payment_time(tmp_path):
    chain, dana, nordfreight = setup(tmp_path)
    assert verify_chain(chain, public_part(dana), public_part(nordfreight)) == []
    two_hours_later = datetime.now(UTC) + timedelta(hours=2)
    assert verify_chain(chain, public_part(dana), public_part(nordfreight), two_hours_later) == [
        "cart merchant: expired_token: The token is expired"
    ]


def test_a_swapped_cart_or_another_intent_breaks_the_chain(tmp_path):
    chain, dana, nordfreight = setup(tmp_path)
    keys = (public_part(dana), public_part(nordfreight))
    other_cart = build_cart({"REEFER-PALLET-RTM-MIL": 20}, nordfreight)
    assert verify_chain(chain.model_copy(update={"cart": other_cart}), *keys) == [
        "link: the payment does not point at this cart",
        "payment: not for this cart's order and total",
    ]
    other_intent = signed_intent(dana, "33 pallet slots, no limit")
    assert verify_chain(chain.model_copy(update={"intent": other_intent}), *keys) == [
        "link: the payment does not point at this intent"
    ]
