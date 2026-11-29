import pytest
from pydantic import ValidationError

from sovereign_hq.sovereign.physical import (
    Command,
    EdgeController,
    Limits,
    ReeferSim,
    celsius_to_thermistor,
    decide,
    from_raw,
    thermistor_to_celsius,
)


def raw(celsius: float, amps: float = 6.0, minute: int = 10, mode: str = "low") -> dict:
    return {
        "unit": "RF-07",
        "minute": minute,
        "thermistor_ohm": celsius_to_thermistor(celsius),
        "door_volts": 0.0,
        "supply_volts": 24.1,
        "compressor_amps": amps,
        "compressor_mode": mode,
    }


def test_raw_signals_become_a_checked_physical_state():
    assert thermistor_to_celsius(10_000) == pytest.approx(25.0)
    assert celsius_to_thermistor(5.0) == pytest.approx(25_925, rel=1e-3)
    state = from_raw(raw(5.0))
    assert state.temperature_c == pytest.approx(5.0) and not state.door_open
    assert decide(state) == "low"
    assert decide(from_raw(raw(9.0))) == "high" and decide(from_raw(raw(2.0))) == "off"
    broken = {**raw(5.0), "thermistor_ohm": 0.0}  # a shorted sensor reads 0 ohms
    with pytest.raises(ValidationError):
        from_raw(broken)
    sim = ReeferSim("RF-07", seed=1)
    readings = [from_raw(sim.step("high")) for _ in range(10)]
    assert readings[-1].temperature_c < readings[0].temperature_c  # cooling works


def test_the_interlock_beats_the_agent():
    edge = EdgeController(Limits())
    order = Command(unit="RF-07", compressor="high", issued_by="agent", reason="warm")
    assert edge.apply(order, minute=1).accepted
    calm = Command(unit="RF-07", compressor="low", issued_by="agent", reason="ok")
    assert "short-cycle" in edge.apply(calm, minute=2).reason
    assert edge.apply(calm, minute=4).accepted
    assert "overcurrent" in edge.interlock(from_raw(raw(5.0, amps=22.0, minute=5)))
    assert edge.mode == "off" and edge.tripped
    refused = edge.apply(order, minute=20)
    assert not refused.accepted and refused.reason == "tripped: needs a manual reset"
    hot = EdgeController(Limits())
    assert "forced high" in hot.interlock(from_raw(raw(13.5, minute=30, mode="off")))
    assert hot.mode == "high"
