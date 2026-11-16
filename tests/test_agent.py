"""The ReAct agent end to end, with scripted model replies."""

import pytest
from helpers import step

from sovereign_hq.agent.approvals import ApprovalStore
from sovereign_hq.agent.guards import LoopDetected, StepLimitExceeded
from sovereign_hq.core.db import open_db


def test_two_tools_then_final_answer(make_agent):
    agent = make_agent(
        "dispatcher",
        [
            step("Look up the shipment.", "find_shipment", shipment_id="SHP-1003"),
            step("Cold cargo: list cooled carriers.", "list_carriers", temperature_controlled=True),
            step("Done.", final="CAR-03, CAR-04 or CAR-06."),
        ],
    )
    result = agent.run("Which carriers could take SHP-1003?")
    assert result.status == "done"
    assert result.steps == 3
    observations = [m["content"] for m in agent.llm.calls[-1] if m["content"].startswith("Obs")]
    assert "vaccines" in observations[0]
    assert "CAR-06" in observations[1] and "CAR-01" not in observations[1]


def test_tool_outside_profile_is_refused(make_agent):
    agent = make_agent(
        "customs_clerk",
        [
            step("Try carriers.", "list_carriers", temperature_controlled=True),
            step("Not my job.", final="Please ask the dispatcher."),
        ],
    )
    agent.run("Which carrier should take SHP-1003?")
    assert "outside your skills" in agent.llm.calls[1][-1]["content"]


def test_step_limit_stops_the_run(make_agent, settings):
    replies = [
        step(f"Look again {n}.", "find_shipment", shipment_id=f"SHP-10{n:02d}")
        for n in range(1, 12)
    ]
    agent = make_agent("dispatcher", replies)
    with pytest.raises(StepLimitExceeded):
        agent.run("Keep looking.")
    assert len(agent.llm.calls) == settings.max_steps


def test_loop_is_warned_then_stopped(make_agent):
    same = step("Look up SHP-1001.", "find_shipment", shipment_id="SHP-1001")
    agent = make_agent("dispatcher", [same, same, same])
    with pytest.raises(LoopDetected):
        agent.run("Where is SHP-1001?")
    assert "You already called find_shipment" in agent.llm.calls[2][-1]["content"]


def test_booking_waits_for_approval_and_resumes_with_change(make_agent, settings):
    agent = make_agent(
        "dispatcher",
        [step("Book it.", "book_carrier", shipment_id="SHP-1003", carrier_id="CAR-03")],
    )
    paused = agent.run("Book a cooled carrier for SHP-1003.")
    assert paused.status == "awaiting_approval"
    with open_db(settings.state_db) as db:
        assert db.execute("SELECT COUNT(*) FROM bookings").fetchone()[0] == 0

    store = ApprovalStore(settings.state_db)
    approval = store.decide(paused.approval_id, True, changes={"carrier_id": "CAR-04"})
    resumed = make_agent("dispatcher", [step("Report.", final="Booked with CAR-04.")])
    result = resumed.resume(approval)
    assert result.status == "done"
    assert "201.50 EUR" in resumed.llm.calls[0][-1]["content"]
    with open_db(settings.state_db) as db:
        assert db.execute("SELECT carrier_id FROM bookings").fetchone()[0] == "CAR-04"


def test_rejected_booking_is_never_made(make_agent, settings):
    agent = make_agent(
        "dispatcher",
        [step("Book it.", "book_carrier", shipment_id="SHP-1010", carrier_id="CAR-02")],
    )
    paused = agent.run("Book a carrier for SHP-1010.")
    approval = ApprovalStore(settings.state_db).decide(paused.approval_id, False, "Wait.")
    resumed = make_agent("dispatcher", [step("Explain.", final="Rejected: wait.")])
    resumed.resume(approval)
    assert "rejected book_carrier: Wait." in resumed.llm.calls[0][-1]["content"]
    with open_db(settings.state_db) as db:
        assert db.execute("SELECT COUNT(*) FROM bookings").fetchone()[0] == 0
