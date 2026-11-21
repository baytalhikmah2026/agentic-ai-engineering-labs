"""Try-heal-retry: patches are tried one by one, always from the state saved before the crash."""

from helpers import FakeLLM

from sovereign_hq.healing.heal import Healer, heal_loop, self_healing
from sovereign_hq.healing.sandbox import DockerSandbox, SandboxResult

FIXED = """def totals(state):
    return {"total": sum(state["rates"][code.upper()] for code in state["codes"])}
"""


def local_run(code: str, entry: str, state: dict) -> SandboxResult:
    """A stand-in for the Docker sandbox: runs the (test-only) patch right here."""
    namespace: dict = {}
    try:
        exec(code, namespace)
        return SandboxResult(True, namespace[entry](state), "")
    except Exception as error:
        return SandboxResult(False, None, f"{type(error).__name__}: {error}")


def totals(state: dict) -> dict:
    state["done"] = True  # a half-finished change the crash leaves behind
    return {"total": sum(state["rates"][code] for code in state["codes"])}


def fresh_state() -> dict:
    return {"rates": {"EUR": 1.0, "USD": 2.0}, "codes": ["eur", "usd"]}


def test_the_loop_tries_patch_after_patch_from_the_same_state():
    llm = FakeLLM(
        [
            {"explanation": "first idea", "code": "def totals(state):\n    return 1 / 0\n"},
            {"explanation": "upper-case the codes", "code": FIXED},
        ]
    )
    original, crashed = "def totals(state): ...\n", "KeyError: 'eur'"
    report = heal_loop(local_run, Healer(llm), original, "totals", fresh_state(), crashed)
    assert report.ok and report.output == {"total": 3.0} and report.heals == 2
    assert report.attempts[1].error.startswith("ZeroDivisionError")
    assert "KeyError: 'eur'" in llm.calls[0][-1]["content"]
    assert "ZeroDivisionError" in llm.calls[1][-1]["content"]  # the second patch saw the new error


def test_the_decorator_heals_in_the_sandbox_without_the_crash_leftovers():
    seen = []

    def run(code: str, entry: str, state: dict) -> SandboxResult:
        seen.append(dict(state))
        return local_run(code, entry, state)

    reports = []
    llm = FakeLLM([{"explanation": "upper-case the codes", "code": FIXED}])
    job = self_healing(run, Healer(llm), on_heal=reports.append)(totals)
    state = fresh_state()
    assert job(state) == {"total": 3.0}
    assert state["done"] and "done" not in seen[0]  # the patch started from the saved copy
    assert "def totals(state: dict) -> dict:" in llm.calls[0][-1]["content"]
    assert reports[0].heals == 1
    command = " ".join(DockerSandbox().command("shq-sandbox-test"))
    assert "--network none" in command and "--read-only" in command
