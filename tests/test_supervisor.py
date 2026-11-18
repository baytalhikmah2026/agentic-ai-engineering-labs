"""The supervisor routes work, hands over only accepted facts, and demands a redo."""

from helpers import FakeLLM

from sovereign_hq.orchestration.supervisor import Supervisor


def delegate(worker: str, task: str) -> dict:
    return {"thought": f"{worker} next", "worker": worker, "task": task, "final_answer": None}


def test_supervisor_redoes_weak_work_and_passes_facts_on():
    finish = {"thought": "done", "worker": None, "task": "", "final_answer": "CAR-05, papers ok."}
    llm = FakeLLM(
        [
            delegate("dispatcher", "Choose a carrier for SHP-1010."),
            {"accept": False, "feedback": "Name the carrier ID."},
            {"accept": True, "feedback": ""},
            delegate("customs_clerk", "List the customs papers for SHP-1010."),
            {"accept": True, "feedback": ""},
            finish,
        ]
    )
    asked = {"dispatcher": [], "customs_clerk": []}

    def dana(task: str) -> str:
        asked["dispatcher"].append(task)
        return "Anatolia Express" if len(asked["dispatcher"]) == 1 else "CAR-05 Anatolia Express"

    def omar(task: str) -> str:
        asked["customs_clerk"].append(task)
        return "Commercial invoice, certificate of origin."

    team = {"dispatcher": ("carriers", dana), "customs_clerk": ("customs", omar)}
    result = Supervisor(llm, team).run("Get SHP-1010 ready.")  # type: ignore[arg-type]
    assert result.answer == "CAR-05, papers ok."
    assert [h.attempts for h in result.handoffs] == [2, 1]
    assert "What to fix: Name the carrier ID." in asked["dispatcher"][1]
    assert "from dispatcher: CAR-05 Anatolia Express" in asked["customs_clerk"][0]


def test_unknown_workers_are_reported_not_called():
    llm = FakeLLM(
        [
            delegate("accountant", "Pay the invoice."),
            {"thought": "stop", "worker": None, "task": "", "final_answer": "No accountant here."},
        ]
    )
    result = Supervisor(llm, {}).run("Pay it.")  # type: ignore[arg-type]
    assert result.handoffs[0].result == "No such worker."
    assert result.answer == "No accountant here."
