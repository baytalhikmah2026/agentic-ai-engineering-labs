"""Trajectories: spans become steps, pivotal moments are tagged, and two runs can be compared."""

import json

from helpers import step

from sovereign_hq.ops.trajectory import AgentRun, agent_runs, compare


def span(span_id, name, parent=None, **attributes):
    return {"span_id": span_id, "parent_id": parent, "name": name, "attributes": attributes}


def llm(span_id, reply):
    text = reply if isinstance(reply, str) else json.dumps(reply)
    return span(span_id, "llm.chat", "run", **{"output.value": text})


def test_setback_pivot_repair_and_decision_are_tagged():
    spans = [
        span("run", "agent.dispatcher", **{"shq.shipment_id": "SHP-9999"}),
        llm("a", step("look it up", "find_shipment", shipment_id="SHP-9999")),
        span("t1", "tool.find_shipment", "run", **{"output.value": "No shipment SHP-9999."}),
        llm("b", step("try the carriers", "list_carriers", temperature_controlled=True)),
        span("t2", "tool.list_carriers", "run", **{"output.value": "[]"}),
        llm("c", "I am not sure"),
        llm("d", step("explain", final="SHP-9999 does not exist.")),
    ]
    (run,) = agent_runs(spans)
    assert run.shipment_id == "SHP-9999"
    assert [s.tags for s in run.steps] == [["setback"], ["pivot"], ["repair"], ["decision"]]
    signatures = [s.signature for s in run.steps]
    assert signatures == ["find_shipment", "list_carriers", "repair", "answer"]


def test_compare_finds_the_first_step_where_two_runs_part_ways():
    good = agent_runs([
        span("run", "agent.dispatcher"),
        llm("a", step("look", "find_shipment", shipment_id="SHP-1003")),
        llm("b", step("carriers", "list_carriers", temperature_controlled=True)),
        llm("c", step("done", final="Book CAR-03.")),
    ])[0]
    bad = AgentRun("agent.dispatcher", "SHP-9999", good.steps[:1] + good.steps[2:])
    difference = compare(good, bad)
    assert difference.first_divergence == 2
    assert difference.rows == [
        ("equal", "find_shipment", "find_shipment"),
        ("delete", "list_carriers", "-"),
        ("equal", "answer", "answer"),
    ]
