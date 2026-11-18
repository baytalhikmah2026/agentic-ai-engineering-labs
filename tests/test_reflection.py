"""Reflection: self-critique, a rule-based cold eye, a second judge, and patience."""

from pathlib import Path

from helpers import FakeLLM

from sovereign_hq.core.seed import SeedData
from sovereign_hq.orchestration.reflection import ReflectionLoop

SEED = SeedData(Path(__file__).resolve().parents[1] / "data")
NO_PROBLEMS = {"problems": []}


def rec(carrier: str, total: float) -> dict:
    reason = "Best fit for this shipment."
    return {"shipment_id": "SHP-1003", "carrier_id": carrier, "total_eur": total, "reason": reason}


def test_validator_catches_what_self_critique_missed():
    writer = FakeLLM([rec("CAR-01", 130.2), NO_PROBLEMS, rec("CAR-04", 201.5), NO_PROBLEMS])
    judge = FakeLLM([{"passed": True, "reasons": []}])
    result = ReflectionLoop(writer, judge, SEED).run("SHP-1003")  # type: ignore[arg-type]
    assert result.passed and len(result.attempts) == 2
    assert result.attempts[0].rule_problems == [
        "CAR-01 has no cooling, but the cargo must stay cold."
    ]
    assert "CAR-01 has no cooling" in writer.calls[2][1]["content"]
    assert len(judge.calls) == 1  # the judge only sees drafts that pass the rules


def test_patience_runs_out_and_the_price_rule_holds():
    doubt = {"problems": ["price looks off"]}
    writer = FakeLLM([rec("CAR-04", 999.0), doubt, rec("CAR-04", 205.0)])
    loop = ReflectionLoop(writer, None, SEED, patience=1)  # type: ignore[arg-type]
    result = loop.run("SHP-1003")
    assert not result.passed
    assert result.attempts[0].self_critique == ["price looks off"]
    assert result.attempts[0].rule_problems == [
        "The total should be about 201.50 EUR, not 205.00."
    ]
