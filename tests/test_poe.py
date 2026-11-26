"""Proof of execution: attested results verify; changed results, replays and other code don't."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from sovereign_hq.federation import coldchain
from sovereign_hq.federation.carrier import CarrierDesk
from sovereign_hq.federation.contract import open_contract
from sovereign_hq.federation.keys import agent_key
from sovereign_hq.federation.negotiation import Probe, load_partner, verify_bid
from sovereign_hq.federation.poe import (
    WORKLOAD,
    AttestedResult,
    check_proof,
    run_attested,
    simulated_logger,
)
from sovereign_hq.trust.attestation import TrustPolicy, Verifier
from sovereign_hq.trust.enclave import Enclave
from sovereign_hq.trust.hardware import SimulatedCPU, measure

PARTNERS = Path(__file__).resolve().parents[1] / "agents" / "partners"
CODE = Path(coldchain.__file__)


def verifier_for(cpu: SimulatedCPU, measurement: str) -> Verifier:
    policy = TrustPolicy(
        trusted_platforms=[cpu.platform_key()], allowed_measurements={WORKLOAD: [measurement]}
    )
    return Verifier(policy)


def test_an_attested_result_verifies_and_any_change_is_caught(tmp_path):
    cpu = SimulatedCPU(tmp_path / "chip")
    enclave = Enclave(cpu, WORKLOAD, CODE)
    readings = simulated_logger("ctr-demo", hours=24)
    assert len(readings) == 49 and readings[3] == {"minute": 90, "celsius": 8.9}
    verifier = verifier_for(cpu, measure(CODE.read_bytes()))
    nonce = verifier.challenge()
    proof = run_attested(enclave, readings, "f" * 64, nonce)
    assert proof.result() == coldchain.check_readings(readings)
    assert proof.result()["minutes_outside"] == 30 and proof.result()["compliant"]
    assert check_proof(proof, verifier, "f" * 64, nonce) == []
    replay = check_proof(proof, verifier, "f" * 64, nonce)
    assert "nonce: unknown or already used (a replay?)" in replay
    nonce = verifier.challenge()
    honest = run_attested(enclave, readings, "f" * 64, nonce)
    rosy = honest.model_copy(update={"result_json": honest.result_json.replace("30", "0")})
    assert check_proof(rosy, verifier, "f" * 64, nonce) == [
        "the result or manifest doesn't match what the chip signed"
    ]
    strict = verifier_for(cpu, "0" * 64)  # someone else's idea of the right code
    other_nonce = strict.challenge()
    other = run_attested(enclave, readings, "f" * 64, other_nonce)
    assert "measurement: not on the allow-list for 'coldchain'" in check_proof(
        other, strict, "f" * 64, other_nonce
    )


def test_a_carrier_proves_work_only_for_booked_contracts(tmp_path):
    gulf = load_partner(PARTNERS, "gulf-reefer")
    carrier_key, hq_key = agent_key(tmp_path, gulf.partner_id), agent_key(tmp_path, "hq")
    desk = CarrierDesk(gulf, carrier_key, trust_dir=tmp_path / "trust")
    now = datetime.now(UTC)
    probe = Probe(
        probe_id="prb-1",
        requester="caravan-hq",
        origin="Istanbul TR",
        destination="Dubai AE",
        weight_kg=420,
        temperature_controlled=True,
        deadline=now + timedelta(days=14),
    )
    token = desk.handle(probe.model_dump(mode="json"), now)["token"]
    bid = verify_bid(token, carrier_key.public_key(), gulf.public_url, "caravan-hq")
    contract = open_contract(bid, gulf.public_url, hq_key)
    desk.handle({"kind": "commit", "contract": contract.model_dump(mode="json")}, now)

    unknown = desk.handle({"kind": "execute", "contract_fingerprint": "0" * 64, "nonce": "n"})
    assert unknown == {"kind": "refused", "reason": "no booked contract with this fingerprint"}

    assert desk.enclave is not None
    verifier = verifier_for(desk.enclave.cpu, measure(CODE.read_bytes()))
    nonce = verifier.challenge()
    job = {"kind": "execute", "contract_fingerprint": contract.fingerprint, "nonce": nonce}
    answer = desk.handle(job)
    proof = AttestedResult.model_validate(answer)
    assert answer["kind"] == "attested" and proof.result()["readings"] == 110 * 2 + 1
    assert check_proof(proof, verifier, contract.fingerprint, nonce) == []
