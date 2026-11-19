"""Cart mandates: NordFreight's signed cart checks out; edited, stale or foreign carts do not."""

import time

import pytest

from sovereign_hq.commerce.merchant import CART_MINUTES, build_cart, check_cart
from sovereign_hq.commerce.signing import SignatureError, party_key, public_part

ORDER = {"REEFER-PALLET-RTM-MIL": 12, "CUSTOMS-DOCS-EU": 1}


def test_a_signed_cart_has_the_right_items_total_and_claims(tmp_path):
    key = party_key(tmp_path, "nordfreight")
    cart = build_cart(ORDER, key)
    details = cart.contents.payment_request.details
    assert [item.amount.value for item in details.display_items] == [1740.0, 35.0]
    assert details.total.amount.value == 1775.0
    claims = check_cart(cart, public_part(key))
    assert claims["exp"] - claims["iat"] == CART_MINUTES * 60
    assert claims["sub"] == cart.contents.id


def test_edited_stale_or_foreign_carts_are_rejected(tmp_path):
    key = party_key(tmp_path, "nordfreight")
    cart = build_cart(ORDER, key)
    cheaper = cart.model_copy(deep=True)
    cheaper.contents.payment_request.details.total.amount.value = 1575.0
    with pytest.raises(SignatureError, match="cart_hash"):
        check_cart(cheaper, public_part(key))
    later = int(time.time()) + CART_MINUTES * 60 + 5
    with pytest.raises(SignatureError, match="expired"):
        check_cart(cart, public_part(key), now=later)
    impostor = party_key(tmp_path, "impostor")
    with pytest.raises(SignatureError, match="merchant"):
        check_cart(build_cart(ORDER, impostor), public_part(key))
