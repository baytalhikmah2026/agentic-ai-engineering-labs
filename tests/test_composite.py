"""Composite attestation: CPU and GPU pass together, or not at all."""

from sovereign_hq.trust.attestation import TrustPolicy, Verifier, make_quote
from sovereign_hq.trust.enclave import Enclave
from sovereign_hq.trust.gpu import SimulatedGPU
from sovereign_hq.trust.hardware import SimulatedCPU


def setup(tmp_path):
    code = tmp_path / "workload.py"
    code.write_text("def price():\n    return 1\n")
    enclave = Enclave(SimulatedCPU(tmp_path / "trust"), "pricing", code)
    gpu = SimulatedGPU(tmp_path / "trust")
    policy = TrustPolicy(
        trusted_platforms=[enclave.cpu.platform_key()],
        allowed_measurements={"pricing": [enclave.measurement]},
        trusted_gpus=[gpu.gpu_key()],
    )
    return enclave, gpu, Verifier(policy)


def attest(enclave, gpu, verifier):
    nonce = verifier.challenge()
    evidence = gpu.evidence(nonce)
    return verifier.verify_composite(make_quote(enclave, nonce, evidence.digest()), evidence)


def test_a_genuine_cpu_and_gpu_pass_and_a_debug_gpu_does_not(tmp_path):
    enclave, gpu, verifier = setup(tmp_path)
    assert attest(enclave, gpu, verifier).ok
    gpu.debug = True
    gpu.cc_mode = "off"
    assert attest(enclave, gpu, verifier).reasons == [
        "gpu: confidential-computing mode is off",
        "gpu: debug mode is on",
    ]


def test_mixed_evidence_and_unknown_gpus_are_rejected(tmp_path):
    enclave, gpu, verifier = setup(tmp_path)
    nonce = verifier.challenge()
    old_evidence = gpu.evidence(verifier.challenge())
    quote = make_quote(enclave, nonce, gpu.evidence(nonce).digest())
    reasons = verifier.verify_composite(quote, old_evidence).reasons
    assert reasons == [
        "gpu nonce: does not answer this challenge",
        "binding: the CPU quote does not vouch for this GPU report",
    ]
    stranger = SimulatedGPU(tmp_path / "other-gpu-dir")
    assert attest(enclave, stranger, verifier).reasons == ["gpu: not a trusted GPU"]
