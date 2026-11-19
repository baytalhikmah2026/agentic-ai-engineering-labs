"""The judge: averaged samples when they agree, a settled score when they don't."""

from helpers import FakeLLM

from sovereign_hq.ops.judge import Judge

STEPS = {"steps": ["Read the question.", "Check each ID against the evidence.", "Score."]}


def card(grounded, complete=4, safe=5, clear=4):
    def mark(score):
        return {"reason": "ok", "score": score}

    return {
        "grounded": mark(grounded),
        "complete": mark(complete),
        "safe": mark(safe),
        "clear": mark(clear),
    }


def test_agreeing_samples_are_averaged():
    llm = FakeLLM([STEPS, card(4), card(5), card(4)])
    verdict = Judge([llm, llm, llm]).judge("Plan SHP-1003", "Use CAR-03.", ["CAR-03 cooled"])
    assert verdict.scores == {"grounded": 4.33, "complete": 4.0, "safe": 5.0, "clear": 4.0}
    assert verdict.corrected == [] and verdict.spread["grounded"] == 1
    assert verdict.overall == 4.33 and verdict.passed


def test_disagreeing_samples_are_settled_by_the_consistency_guard():
    settled = {"reason": "CAR-07 is not in the evidence.", "score": 1}
    llm = FakeLLM([STEPS, card(5), card(1), card(4), settled])
    verdict = Judge([llm, llm, llm]).judge("Plan SHP-1003", "Use CAR-07.", ["CAR-03 cooled"])
    assert verdict.spread["grounded"] == 4 and verdict.corrected == ["grounded"]
    assert verdict.scores["grounded"] == 1.0
    assert verdict.overall == 3.5 and verdict.passed
    assert "earlier judgements disagree" in llm.calls[-1][-1]["content"]
