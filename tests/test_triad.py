"""The triad: inspection gates, loops back to builder or planner, and separated contexts."""

from helpers import FakeLLM

from sovereign_hq.orchestration.triad import Triad

FACTS = {"shipment_id": "SHP-1010", "cargo": "battery modules"}
PLAN = {
    "steps": ["State the shipment and cargo", "Name the next action for the team"],
    "acceptance": ["Mentions the hazardous goods check", "Under 120 words"],
}
GOOD = {"note": "SHP-1010 carries battery modules. Next: book a carrier, check dangerous goods."}
PASS = {"passed": True, "failed_checks": [], "send_back_to": "builder"}
REDO = {"passed": False, "failed_checks": ["no hazardous goods check"], "send_back_to": "builder"}


def test_gates_and_reviewer_send_work_back_until_it_passes():
    llm = FakeLLM(
        [
            PLAN,
            {"note": "Battery modules are waiting in Valencia for a carrier to pick them up."},
            {"note": "SHP-1010 carries battery modules. Next: book a carrier for Tunis."},
            REDO,
            GOOD,
            PASS,
        ]
    )
    triad = Triad(llm, max_cycles=4)  # type: ignore[arg-type]
    result = triad.run("Write a handover note.", FACTS, "SHP-1010")
    assert result.passed and result.cycles == 3
    assert result.history[0] == "cycle 1: note stopped at gate 2: The note must mention SHP-1010."
    builder_prompts = [c[1]["content"] for c in llm.calls if "builder" in c[0]["content"]]
    assert len(builder_prompts) == 3
    assert all("Under 120 words" not in prompt for prompt in builder_prompts)
    assert "no hazardous goods check" in builder_prompts[2]


def test_a_vague_plan_is_stopped_and_redone():
    vague = {"steps": ["Write", "Check it"], "acceptance": ["Short", "Clear"]}
    llm = FakeLLM([vague, PLAN, GOOD, PASS])
    result = Triad(llm).run("Write a handover note.", FACTS, "SHP-1010")  # type: ignore[arg-type]
    assert result.history == [
        "cycle 1: plan stopped at gate 1: Every step needs at least three words.",
        "cycle 2: review passed",
    ]
    assert "Every step needs at least three words." in llm.calls[1][1]["content"]
