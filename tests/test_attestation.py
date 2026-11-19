"""Remote attestation: genuine, fresh quotes pass; replays, unknown code and edits are rejected."""

from sovereign_hq.trust.attestation import TrustPolicy, Verifier, make_quote
from sovereign_hq.trust.enclave import Enclave
from sovereign_hq.trust.hardware import SimulatedCPU


def make_enclave(tmp_path, cpu_dir="trust"):
    code = tmp_path / "workload.py"
    code.write_text("def price():\n    return 1\n")
    return Enclave(SimulatedCPU(tmp_path / cpu_dir), "pricing", code)


def test_a_genuine_fresh_quote_passes_once(tmp_path):
    enclave = make_enclave(tmp_path)
    policy = TrustPolicy(
        trusted_platforms=[enclave.cpu.platform_key()],
        allowed_measurements={"pricing": [enclave.measurement]},
    )
    verifier = Verifier(policy)
    quote = make_quote(enclave, verifier.challenge())
    assert verifier.verify(quote).ok
    replayed = verifier.verify(quote)
    assert not replayed.ok
    assert replayed.reasons == ["nonce: unknown or already used (a replay?)"]


def test_unknown_code_unknown_chip_and_edited_quotes_are_rejected(tmp_path):
    enclave = make_enclave(tmp_path)
    verifier = Verifier(TrustPolicy(trusted_platforms=[enclave.cpu.platform_key()]))
    verdict = verifier.verify(make_quote(enclave, verifier.challenge()))
    assert verdict.reasons == ["measurement: not on the allow-list for 'pricing'"]

    policy = TrustPolicy(
        trusted_platforms=[enclave.cpu.platform_key()],
        allowed_measurements={"pricing": [enclave.measurement]},
    )
    verifier = Verifier(policy)
    stranger = make_enclave(tmp_path, cpu_dir="other-cpu")
    assert "platform: not a trusted chip" in verifier.verify(
        make_quote(stranger, verifier.challenge())
    ).reasons

    quote = make_quote(enclave, verifier.challenge())
    edited = quote.model_copy(update={"enclave": "customs"})
    reasons = verifier.verify(edited).reasons
    assert "signature: the quote was not signed by this platform key" in reasons
