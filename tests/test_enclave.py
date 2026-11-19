"""The enclave simulator: sealed data opens only for the same code on the same CPU."""

import pytest

from sovereign_hq.trust.enclave import Enclave, SealError
from sovereign_hq.trust.hardware import SimulatedCPU, measure


def test_sealed_data_opens_only_in_the_same_enclave_on_the_same_cpu(tmp_path):
    code = tmp_path / "workload.py"
    code.write_text("def price():\n    return 1\n")
    enclave = Enclave(SimulatedCPU(tmp_path / "trust"), "pricing", code)
    blob = enclave.seal(b"0.18")
    assert b"0.18" not in blob
    assert enclave.unseal(blob) == b"0.18"
    after_restart = Enclave(SimulatedCPU(tmp_path / "trust"), "pricing", code)
    assert after_restart.unseal(blob) == b"0.18"
    with pytest.raises(SealError):
        Enclave(SimulatedCPU(tmp_path / "other-cpu"), "pricing", code).unseal(blob)


def test_changed_code_or_changed_data_cannot_unseal(tmp_path):
    code = tmp_path / "workload.py"
    code.write_text("def price():\n    return 1\n")
    cpu = SimulatedCPU(tmp_path / "trust")
    blob = Enclave(cpu, "pricing", code).seal(b"0.18")
    tampered = bytearray(blob)
    tampered[-1] ^= 1
    with pytest.raises(SealError):
        Enclave(cpu, "pricing", code).unseal(bytes(tampered))
    code.write_text("def price():\n    return 2\n")
    with pytest.raises(SealError):
        Enclave(cpu, "pricing", code).unseal(blob)
    assert measure(b"a\r\nb") == measure(b"a\nb")
