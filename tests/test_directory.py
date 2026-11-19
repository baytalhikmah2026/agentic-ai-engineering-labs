"""Merchant key sets: carts verify with the published key; impostors and replays are refused."""

import pytest
from fastapi.testclient import TestClient

from sovereign_hq.commerce.directory import JWKS_PATH, CartVerifier, fetch_key_set, jwks_app
from sovereign_hq.commerce.merchant import build_cart
from sovereign_hq.commerce.signing import SignatureError, party_key

ORDER = {"REEFER-PALLET-RTM-MIL": 12}


def key_set(tmp_path):
    nordfreight = party_key(tmp_path, "nordfreight")
    client = TestClient(jwks_app({"nordfreight": nordfreight}))
    published = client.get(JWKS_PATH).json()
    assert "d" not in published["keys"][0]  # the private part is never published
    return nordfreight, fetch_key_set(client, JWKS_PATH)


def test_a_cart_verifies_once_with_the_published_key(tmp_path):
    nordfreight, keys = key_set(tmp_path)
    verifier = CartVerifier(keys, tmp_path / "seen.json")
    cart = build_cart(ORDER, nordfreight)
    assert verifier.verify(cart)["iss"] == "nordfreight"
    with pytest.raises(SignatureError, match="replay"):
        CartVerifier(keys, tmp_path / "seen.json").verify(cart)  # also after a restart


def test_an_impostor_using_nordfreights_name_is_refused(tmp_path):
    _, keys = key_set(tmp_path)
    # The impostor signs with its own key, but the header still says kid "nordfreight"
    impostor_cart = build_cart(ORDER, party_key(tmp_path, "impostor"))
    with pytest.raises(SignatureError, match="merchant"):
        CartVerifier(keys, tmp_path / "seen.json").verify(impostor_cart)
