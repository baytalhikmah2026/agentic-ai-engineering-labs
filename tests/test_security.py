"""A2A security: certificates from one CA with timely renewal, and scoped OAuth tokens."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from sovereign_hq.federation.card import sign_card
from sovereign_hq.federation.carrier import CarrierDesk, partner_card
from sovereign_hq.federation.keys import agent_key
from sovereign_hq.federation.negotiation import NEGOTIATION_EXT, Probe, load_partner
from sovereign_hq.federation.oauth import BearerAuth, ClientRegistry, idp_app
from sovereign_hq.federation.pki import init_pki, load_cert, needs_rotation, rotate
from sovereign_hq.federation.server import build_app

PARTNERS = Path(__file__).resolve().parents[1] / "agents" / "partners"
ISSUER = "https://idp.test"


def test_certificates_come_from_the_ca_and_are_renewed_a_week_early(tmp_path):
    now = datetime.now(UTC)
    init_pki(tmp_path, "caravan-hq", now)
    ca, server = load_cert(tmp_path / "ca.crt"), load_cert(tmp_path / "server.crt")
    assert server.issuer == ca.subject
    ca.public_key().verify(  # raises if the CA didn't sign it
        server.signature, server.tbs_certificate_bytes, ec.ECDSA(server.signature_hash_algorithm)
    )
    names = server.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert "localhost" in names.get_values_for_type(x509.DNSName)
    assert not needs_rotation(server, now)
    later = now + timedelta(days=24)  # 6 days left
    assert needs_rotation(server, later)
    assert rotate(tmp_path, "caravan-hq", later) == ["server", "client"]
    assert load_cert(tmp_path / "server.crt").serial_number != server.serial_number


def rpc(data: dict) -> dict:
    message = {
        "messageId": uuid4().hex,
        "role": "ROLE_USER",
        "parts": [{"data": data}],
        "extensions": [NEGOTIATION_EXT],
    }
    return {"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": {"message": message}}


def test_tokens_carry_scopes_and_partners_enforce_them(tmp_path):
    registry = ClientRegistry(tmp_path / "clients.json")
    secret = registry.register("caravan-hq", ["agent:negotiate"])
    assert registry.check("caravan-hq", "wrong") is None
    idp_key = agent_key(tmp_path, "idp")
    idp = TestClient(idp_app(registry, idp_key, ISSUER))
    form = {"grant_type": "client_credentials", "scope": "agent:negotiate"}
    granted = idp.post("/oauth/token", data=form, auth=("caravan-hq", secret)).json()
    assert granted["token_type"] == "Bearer" and granted["scope"] == "agent:negotiate"
    greedy = {"grant_type": "client_credentials", "scope": "agent:execute"}
    assert idp.post("/oauth/token", data=greedy, auth=("caravan-hq", secret)).status_code == 400
    assert idp.post("/oauth/token", data=form, auth=("caravan-hq", "x")).status_code == 401

    gulf = load_partner(PARTNERS, "gulf-reefer")
    key = agent_key(tmp_path, gulf.partner_id)
    auth = BearerAuth(idp_key.public_key(), ISSUER, protected={"/a2a"})
    card = sign_card(partner_card(gulf), key, gulf.public_url)
    partner = TestClient(build_app(card, CarrierDesk(gulf, key), key.public_key(), auth))
    assert partner.get("/.well-known/agent-card.json").status_code == 200  # still public
    probe = Probe(
        probe_id="prb-1",
        requester="caravan-hq",
        origin="Antwerp BE",
        destination="Riyadh SA",
        weight_kg=310,
        temperature_controlled=True,
        deadline=datetime.now(UTC) + timedelta(days=21),
    ).model_dump(mode="json")
    headers = {"A2A-Version": "1.0", "Authorization": f"Bearer {granted['access_token']}"}
    anonymous = partner.post("/a2a", json=rpc(probe), headers={"A2A-Version": "1.0"})
    assert anonymous.status_code == 401
    bid = partner.post("/a2a", json=rpc(probe), headers=headers).json()
    assert bid["result"]["message"]["parts"][0]["data"]["kind"] == "bid"
    job = {"kind": "execute", "contract_fingerprint": "0" * 64, "nonce": "n"}
    refused = partner.post("/a2a", json=rpc(job), headers=headers).json()
    answer = refused["result"]["message"]["parts"][0]["data"]
    assert answer == {"kind": "refused", "reason": "this token lacks the agent:execute scope"}
