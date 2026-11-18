"""Interleaved planning: one tool per cycle, re-plan every time, pivot on failure."""

from pathlib import Path

from helpers import FakeLLM

from sovereign_hq.agent.tools import build_tools
from sovereign_hq.core.seed import SeedData
from sovereign_hq.orchestration.interleaved import InterleavedPlanner


def step(plan, action=None, final=None, pivot=False, **args) -> dict:
    move = {"action": action, "action_input": args, "final_answer": final}
    return {"thought": "next", "plan": plan, "pivot": pivot, **move}


def tools(tmp_path: Path):
    seed = SeedData(Path(__file__).resolve().parents[1] / "data")
    return build_tools(seed, tmp_path / "hq.sqlite")


def test_one_tool_per_cycle_and_a_fresh_plan_each_time(tmp_path):
    llm = FakeLLM([
        step(["Look up SHP-1003", "List cooled carriers"], "find_shipment", shipment_id="SHP-1003"),
        step(["List cooled carriers", "Answer"], "list_carriers", temperature_controlled=True),
        step(["Answer"], final="Cooled options: CAR-03, CAR-04, CAR-06."),
    ])
    planner = InterleavedPlanner(llm, tools(tmp_path))  # type: ignore[arg-type]
    result = planner.run("Cooled carriers for SHP-1003?")
    assert [cycle.action for cycle in result.cycles] == ["find_shipment", "list_carriers"]
    assert result.pivots == 0
    assert "Observation:" in llm.calls[1][-1]["content"]


def test_a_failed_step_forces_a_pivot(tmp_path):
    plan = ["Look up SHP-1100", "Choose a carrier"]
    llm = FakeLLM([
        step(plan, "find_shipment", shipment_id="SHP-1100"),
        step(plan, "list_carriers", temperature_controlled=False),
        step(["Tell the user"], final="SHP-1100 does not exist; please check the ID.", pivot=True),
    ])
    planner = InterleavedPlanner(llm, tools(tmp_path))  # type: ignore[arg-type]
    result = planner.run("Plan SHP-1100.")
    assert result.cycles[0].observation == "No shipment with ID SHP-1100."
    assert "Your plan did not change" in llm.calls[2][-1]["content"]
    assert result.pivots == 1 and len(result.cycles) == 1
