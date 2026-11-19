"""The key broker: secrets go only to attested enclaves, only by the rules, and only wrapped."""

import pytest
from fastapi.testclient import TestClient

from sovereign_hq.trust.attestation import TrustPolicy, Verifier
from sovereign_hq.trust.broker import EnclaveKeyClient, KeyBroker, KeyRefused, WrappedSecret
from sovereign_hq.trust.enclave import Enclave
from sovereign_hq.trust.hardware import SimulatedCPU
from sovereign_hq.trust.service import create_app


def setup(tmp_path):
    code = tmp_path / "workload.py"
    code.write_text("def price():\n    return 1\n")
    enclave = Enclave(SimulatedCPU(tmp_path / "trust"), "pricing", code)
    policy = TrustPolicy(
        trusted_platforms=[enclave.cpu.platform_key()],
        allowed_measurements={"pricing": [enclave.measurement]},
        release_rules={"margin": ["pricing"], "customs-token": ["customs"]},
    )
    verifier = Verifier(policy)
    broker = KeyBroker(verifier, tmp_path / "vault")
    broker.store("margin", b"0.18")
    broker.store("customs-token", b"tok-7f3a")
    return enclave, verifier, broker


def test_an_attested_enclave_receives_its_secret_wrapped(tmp_path):
    enclave, verifier, broker = setup(tmp_path)
    client = EnclaveKeyClient(enclave)
    wrapped = broker.release(client.request("margin", verifier.challenge()))
    assert "0.18" not in wrapped.model_dump_json()
    assert client.open(wrapped) == b"0.18"

    http = TestClient(create_app(verifier.policy, tmp_path / "vault"))
    over_http = EnclaveKeyClient(enclave)
    nonce = http.post("/challenge").json()["nonce"]
    reply = http.post("/key", json=over_http.request("margin", nonce).model_dump())
    assert over_http.open(WrappedSecret.model_validate(reply.json())) == b"0.18"


def test_other_secrets_swapped_keys_and_bad_names_are_refused(tmp_path):
    enclave, verifier, broker = setup(tmp_path)
    client = EnclaveKeyClient(enclave)
    with pytest.raises(KeyRefused) as refused:
        broker.release(client.request("customs-token", verifier.challenge()))
    assert refused.value.reasons == ["rule: 'pricing' may not receive 'customs-token'"]

    request = client.request("margin", verifier.challenge())
    swapped = request.model_copy(update={"public_key": EnclaveKeyClient(enclave).public_key()})
    with pytest.raises(KeyRefused) as refused:
        broker.release(swapped)
    assert refused.value.reasons == ["binding: the public key is not the one in the attested quote"]

    with pytest.raises(ValueError):
        client.request("Margin!", verifier.challenge())
