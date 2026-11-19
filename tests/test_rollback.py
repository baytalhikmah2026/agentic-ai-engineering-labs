"""Rollback protection: the newest state loads; an older valid copy is refused."""

import pytest

from sovereign_hq.trust.enclave import Enclave
from sovereign_hq.trust.hardware import SimulatedCPU
from sovereign_hq.trust.state import RollbackError, SealedState


def make_state(tmp_path):
    code = tmp_path / "workload.py"
    code.write_text("def price():\n    return 1\n")
    enclave = Enclave(SimulatedCPU(tmp_path / "trust"), "pricing", code)
    return SealedState(enclave, "discount", tmp_path / "discount.sealed")


def test_each_save_counts_up_and_the_newest_state_loads(tmp_path):
    state = make_state(tmp_path)
    assert state.save({"left": 500}) == 1
    assert state.save({"left": 380}) == 2
    assert state.load() == {"left": 380}
    assert state.enclave.cpu.counter("discount") == 2


def test_an_older_copy_is_refused(tmp_path):
    state = make_state(tmp_path)
    state.save({"left": 500})
    old_copy = state.path.read_bytes()
    state.save({"left": 380})
    state.path.write_bytes(old_copy)
    with pytest.raises(RollbackError, match="version 1, but the chip's counter is at 2"):
        state.load()
