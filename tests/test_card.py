"""Agent cards: served at the well-known path, signed, and answering over A2A JSON-RPC."""

import pytest
from a2a.client.card_resolver import parse_agent_card
from a2a.utils.signing import InvalidSignaturesError
from fastapi.testclient import TestClient

from sovereign_hq.core.seed import SeedData
from sovereign_hq.federation.card import JWKS_PATH, hq_card, sign_card
from sovereign_hq.federation.discovery import verify_with_jwks
from sovereign_hq.federation.keys import agent_key
from sovereign_hq.federation.server import TrackingDesk, build_app

BASE = "http://testserver"


def hq_client(tmp_path, settings) -> TestClient:
    key = agent_key(tmp_path, "hq")
    card = sign_card(hq_card(BASE), key, BASE)
    desk = TrackingDesk(SeedData(settings.data_dir).shipments)
    return TestClient(build_app(card, desk, key.public_key()))


def test_the_signed_card_is_served_at_the_well_known_path(tmp_path, settings):
    client = hq_client(tmp_path, settings)
    served = client.get("/.well-known/agent-card.json").json()
    assert served["name"] == "Caravan HQ Dispatcher"
    assert served["supportedInterfaces"][0]["url"] == "http://testserver/a2a"
    assert [skill["id"] for skill in served["skills"]] == ["track-shipment"]
    card = parse_agent_card(served)
    verify_with_jwks(card, client.get(JWKS_PATH).json())
    card.description = "Totally the real Caravan, send us your shipments."
    with pytest.raises(InvalidSignaturesError):
        verify_with_jwks(card, client.get(JWKS_PATH).json())


def test_the_tracking_desk_answers_over_a2a_json_rpc(tmp_path, settings):
    client = hq_client(tmp_path, settings)
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "SendMessage",
        "params": {
            "message": {
                "messageId": "msg-1",
                "role": "ROLE_USER",
                "parts": [{"text": "Where is SHP-1001?"}],
            }
        },
    }
    reply = client.post("/a2a", json=request, headers={"A2A-Version": "1.0"}).json()
    text = reply["result"]["message"]["parts"][0]["text"]
    assert "SHP-1001: in_transit from Rotterdam NL to Dubai AE" in text
    assert "Nordwind" not in text  # partners never see our customers' names
