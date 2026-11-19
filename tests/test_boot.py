"""Measured boot: a clean boot verifies offline; a changed stage or an edited log does not."""

from sovereign_hq.trust.attestation import TrustPolicy
from sovereign_hq.trust.boot import STAGES, golden_values, measured_boot, verify_offline
from sovereign_hq.trust.hardware import SimulatedCPU


def setup(tmp_path):
    stages = {}
    for stage in STAGES:
        stages[stage] = tmp_path / f"{stage}.txt"
        stages[stage].write_text(f"{stage} version 1\n")
    cpu = SimulatedCPU(tmp_path / "trust")
    return stages, cpu, TrustPolicy(trusted_platforms=[cpu.platform_key()])


def test_a_clean_boot_verifies_offline(tmp_path):
    stages, cpu, policy = setup(tmp_path)
    golden = golden_values(stages)
    log = measured_boot(cpu, stages)
    assert [event.stage for event in log.events] == list(STAGES)
    assert verify_offline(log, golden, policy).ok


def test_a_changed_kernel_or_an_edited_log_is_rejected(tmp_path):
    stages, cpu, policy = setup(tmp_path)
    golden = golden_values(stages)
    stages["kernel"].write_text("kernel version 1 with a backdoor\n")
    log = measured_boot(cpu, stages)
    assert verify_offline(log, golden, policy).reasons == [
        "kernel: kernel.txt is not the approved version"
    ]
    log.events[2].digest = golden["kernel"]  # hide the bad kernel in the log
    assert verify_offline(log, golden, policy).reasons == [
        "log: replaying the events does not give the signed PCR (the log was edited)"
    ]
