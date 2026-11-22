"""Self-healing CI: code bugs go to a person, blips get one re-run, and never the same one twice."""

from helpers import FakeLLM

from sovereign_hq.healing.ci import FailedJob, RetryGate, classify_log

DISK = (
    "2026-11-21T09:14:19.8804216Z error: Failed to install: onnxruntime\n"
    "2026-11-21T09:14:19.8804852Z   Caused by: No space left on device (os error 28)\n"
    "2026-11-21T09:14:19.9017333Z ##[error]Process completed with exit code 2.\n"
)
TESTS = "FAILED tests/test_golden.py::test_score - AssertionError\n##[error]exit code 1.\n"


def job(attempt: int = 1, sha: str = "abc123") -> FailedJob:
    return FailedJob(7, attempt, sha, "eval-gate", "https://github.com/x/y/actions/runs/7", "")


def test_rules_tell_infrastructure_from_code_and_the_model_reads_the_rest():
    disk = classify_log(DISK)
    assert (disk.verdict, disk.decided_by) == ("infra_flaw", "rules")
    assert disk.evidence == "Caused by: No space left on device (os error 28)"  # no timestamp
    assert classify_log(TESTS).verdict == "code_bug"
    llm = FakeLLM([{"verdict": "unknown", "reason": "cancelled", "evidence": "canceled"}])
    unclear = classify_log("##[error]The operation was canceled.\n", llm)
    assert (unclear.verdict, unclear.decided_by) == ("unknown", "model")


def test_the_gate_allows_one_rerun_for_a_blip_and_stops_loops(tmp_path):
    gate = RetryGate(tmp_path / "retries.json", max_retries=1)
    disk = classify_log(DISK)
    allowed, _ = gate.decide(job(), disk)
    assert allowed
    gate.record(job(), disk)
    again, why = RetryGate(tmp_path / "retries.json").decide(job(), disk)  # read back from file
    assert not again and "not a blip" in why
    assert gate.decide(job(attempt=2, sha="def456"), disk) == (False, "already re-run 1 time(s)")
    bug, why = gate.decide(job(sha="new"), classify_log(TESTS))
    assert not bug and why.startswith("needs a person")
