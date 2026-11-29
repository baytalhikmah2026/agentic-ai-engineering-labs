from sovereign_hq.hq.mission import Mission, report, run_mission


def test_a_clean_mission_runs_twelve_hours_end_to_end(settings, tmp_path):
    mission = Mission(settings, tmp_path / "mission")
    success, supervisor = run_mission(mission)
    assert success and supervisor.isolated == []
    assert 700 <= mission.clock.minutes <= 720  # about twelve simulated hours
    assert mission.carrier == "delta-cold" and mission.spend_cents == 185_000
    stages = [stage for _, stage, text in supervisor.timeline if text == "started"]
    assert stages == [
        "attest",
        "partitioned-decoding",
        "residency",
        "identity",
        "commerce",
        "cold-chain",
        "guardrails",
    ]
    assert "Result: completed" in report(mission, supervisor, success)


def test_fdir_isolates_a_silent_carrier_and_a_failing_reefer(settings, tmp_path):
    mission = Mission(settings, tmp_path / "mission", faults={"deadlock", "overcurrent"})
    success, supervisor = run_mission(mission)
    assert success
    assert supervisor.isolated == ["merchant:delta-cold", "reefer:RF-07"]
    events = [text for _, _, text in supervisor.timeline]
    assert any(text.startswith("FAULT DETECTED (stalled)") for text in events)
    assert any(text.startswith("RECOVERED: booked gulf-reefer") for text in events)
    assert any("RF-07 tripped" in text for text in events)
    assert mission.carrier == "gulf-reefer" and mission.remaining == 0
