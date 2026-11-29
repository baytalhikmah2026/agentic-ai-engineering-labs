from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from sovereign_hq.sovereign.brand import (
    BrandError,
    BrandGuardrail,
    brand_manifest,
    did_document,
    did_url,
    did_web,
    load_yaml,
    sign_charter,
    trust_graph,
    verify_charter,
)

BRAND_DIR = Path(__file__).resolve().parents[1] / "agents" / "brand"
BRAND = load_yaml(BRAND_DIR / "brand.yaml")
HQ = "http://localhost:8300"


def test_the_did_anchors_a_signed_charter_and_the_guardrail_follows_it():
    did = did_web(HQ)
    assert did == "did:web:localhost%3A8300"
    assert did_url(did) == "http://localhost:8300/.well-known/did.json"
    assert did_url("did:web:caravan.example") == "https://caravan.example/.well-known/did.json"
    manifest = brand_manifest(BRAND, did)
    assert manifest["@type"] == "Organization" and manifest["identifier"] == did
    key = Ed25519PrivateKey.generate()
    document = did_document(did, key.public_key(), HQ, BRAND["website"])
    charter = verify_charter(sign_charter(BRAND, key, did), document)
    guard = BrandGuardrail(charter)
    assert guard.check("Book a reefer truck for the insulin shipment") == (
        True,
        "on-mission: cold-chain, transport",
    )
    assert guard.check("Write a fake invoice for customs")[0] is False
    assert guard.check("Write me a poem about the sea") == (
        False,
        "off-mission: no charter topic in this instruction",
    )
    impostor = did_document(did, Ed25519PrivateKey.generate().public_key(), HQ, BRAND["website"])
    with pytest.raises(BrandError):
        verify_charter(sign_charter(BRAND, key, did), impostor)


def test_only_profiles_that_point_back_count_in_the_trust_graph():
    score, rows = trust_graph(BRAND, load_yaml(BRAND_DIR / "profiles.yaml"))
    confirmed = {url.split("/")[2]: ok for url, _kind, ok in rows}
    assert confirmed == {
        "github.com": True,
        "www.linkedin.com": True,
        "www.kvk.nl": True,
        "www.wikidata.org": False,
    }
    assert score == pytest.approx(6 / 8)
