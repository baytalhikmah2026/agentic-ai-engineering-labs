"""Intent mandates: Dana's signed instructions verify; changed, foreign or expired ones do not."""

from datetime import UTC, datetime, timedelta

import pytest

from sovereign_hq.commerce.models import INTENT_MANDATE_DATA_KEY, IntentMandate
from sovereign_hq.commerce.signing import SignatureError, party_key, public_part, sign, verify

DESCRIPTION = "12 refrigerated pallet slots Rotterdam to Milan, at most 2000 EUR"


def make_intent(hours: int = 24) -> IntentMandate:
    expiry = (datetime.now(UTC) + timedelta(hours=hours)).isoformat(timespec="seconds")
    return IntentMandate(
        natural_language_description=DESCRIPTION, merchants=["nordfreight"], intent_expiry=expiry
    )


def test_a_signed_intent_verifies_and_comes_back_unchanged(tmp_path):
    dana = party_key(tmp_path, "dana")
    assert party_key(tmp_path, "dana").as_dict() == dana.as_dict()  # same key on every run
    intent = make_intent()
    token = sign(intent, dana, "dana", INTENT_MANDATE_DATA_KEY)
    assert verify(token, public_part(dana), IntentMandate, INTENT_MANDATE_DATA_KEY) == intent
    assert not intent.expired()
    assert make_intent(hours=-1).expired()


def test_changed_foreign_or_mistyped_tokens_are_rejected(tmp_path):
    dana, omar = party_key(tmp_path, "dana"), party_key(tmp_path, "omar")
    token = sign(make_intent(), dana, "dana", INTENT_MANDATE_DATA_KEY)
    header, _, signature = token.split(".")
    bigger = make_intent().model_copy(update={"natural_language_description": "20 slots"})
    forged = ".".join([header, sign(bigger, dana, "dana", "x").split(".")[1], signature])
    for bad_token, key in ((forged, dana), (token, omar)):
        with pytest.raises(SignatureError, match="signature"):
            verify(bad_token, public_part(key), IntentMandate, INTENT_MANDATE_DATA_KEY)
    with pytest.raises(SignatureError, match="type"):
        verify(token, public_part(dana), IntentMandate, "ap2.mandates.CartMandate")
