"""The attestation service and the gate: a genuine pod is let in, an unknown chip is not."""

from fastapi.testclient import TestClient

from sovereign_hq.trust.attestation import TrustPolicy
from sovereign_hq.trust.enclave import Enclave
from sovereign_hq.trust.gate import WORKLOAD, run_gate
from sovereign_hq.trust.hardware import SimulatedCPU
from sovereign_hq.trust.service import create_app


def enrolled_policy(trust_dir):
    enclave = Enclave(SimulatedCPU(trust_dir), "pricing", WORKLOAD)
    return TrustPolicy(
        trusted_platforms=[enclave.cpu.platform_key()],
        allowed_measurements={"pricing": [enclave.measurement]},
    )


def test_the_gate_passes_with_the_enrolled_chip(tmp_path):
    client = TestClient(create_app(enrolled_policy(tmp_path / "node")))
    assert client.get("/healthz").json() == {"status": "ok"}
    verdict = run_gate(client, tmp_path / "node")
    assert verdict.ok
    assert verdict.reasons == ["all checks passed"]


def test_the_gate_fails_with_a_stranger_chip(tmp_path):
    client = TestClient(create_app(enrolled_policy(tmp_path / "node")))
    verdict = run_gate(client, tmp_path / "stranger")
    assert not verdict.ok
    assert verdict.reasons == ["platform: not a trusted chip"]
