"""Dispute bundles: a genuine bundle holds; swapped keys or an edited amount do not."""

from datetime import UTC, datetime, timedelta

from sovereign_hq.commerce.chain import build_chain
from sovereign_hq.commerce.dispute import EvidenceBundle, check, pack, summary
from sovereign_hq.commerce.merchant import build_cart
from sovereign_hq.commerce.models import INTENT_MANDATE_DATA_KEY, IntentMandate
from sovereign_hq.commerce.signing import party_key, public_part, sign


def make_bundle(tmp_path):
    dana, nordfreight = party_key(tmp_path, "dana"), party_key(tmp_path, "nordfreight")
    expiry = (datetime.now(UTC) + timedelta(hours=24)).isoformat(timespec="seconds")
    intent = IntentMandate(
        natural_language_description="12 reefer slots, at most 2000 EUR",
        merchants=["nordfreight"],
        intent_expiry=expiry,
    )
    token = sign(intent, dana, "dana", INTENT_MANDATE_DATA_KEY)
    cart = build_cart({"REEFER-PALLET-RTM-MIL": 12}, nordfreight)
    chain = build_chain(token, cart, dana, "dana")
    payment_id = chain.payment.payment_mandate_contents.payment_mandate_id
    paid = {"memo": payment_id, "tx": "0x9a3f", "block": 3}
    bundle = pack(chain, public_part(dana), public_part(nordfreight), paid)
    trusted = {"user": dana.thumbprint(), "merchant": nordfreight.thumbprint()}
    return bundle, trusted


def test_a_genuine_bundle_holds_and_tells_the_story(tmp_path):
    bundle, trusted = make_bundle(tmp_path)
    again = EvidenceBundle.model_validate_json(bundle.model_dump_json())  # as read from a file
    assert check(again, trusted) == []
    story = summary(again)
    assert story[0] == "Instruction (signed by the user): 12 reefer slots, at most 2000 EUR"
    assert any("1740.00 EUR" in line for line in story)


def test_swapped_keys_or_an_edited_amount_are_caught(tmp_path):
    bundle, trusted = make_bundle(tmp_path)
    forged = bundle.model_copy(deep=True)
    forged.keys["user"] = public_part(party_key(tmp_path, "mallory")).as_dict()
    assert check(forged, trusted) == [
        "keys: the user key in the bundle is not the trusted one"
    ]
    edited = bundle.model_copy(deep=True)
    edited.chain.payment.payment_mandate_contents.payment_details_total.amount.value = 1240.0
    assert check(edited, trusted) == [
        "link: the payment contents were changed",
        "payment: not for this cart's order and total",
    ]
