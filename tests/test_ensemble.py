"""Ensemble voting: spoiled ballots, majority, weighted vote and the quorum."""

from helpers import FakeLLM

from sovereign_hq.orchestration.ensemble import Ensemble, Voter

ALLOWED = {"CAR-03", "CAR-04", "CAR-06"}


def voter(name: str, choice: str, confidence: float, weight: float = 1.0) -> Voter:
    ballot = {"choice": choice, "confidence": confidence, "reason": "my view on it"}
    llm = FakeLLM([ballot])
    return Voter(name, llm, "You care about one thing.", weight)  # type: ignore[arg-type]


def test_weighted_majority_with_a_spoiled_ballot():
    panel = Ensemble(
        [
            voter("reliability", "CAR-04", 0.9),
            voter("cost", "CAR-04", 0.6),
            voter("risk", "CAR-03", 0.9, weight=0.5),
            voter("rogue", "CAR-01", 1.0),
        ]
    )
    decision = panel.decide("Which carrier for SHP-1003?", {}, ALLOWED)
    assert (decision.majority, decision.weighted) == ("CAR-04", "CAR-04")
    assert decision.weighted_share == 0.77 and decision.quorum_reached
    assert decision.spoiled == {"rogue": "CAR-01 is not an allowed choice"}


def test_a_split_vote_reaches_no_quorum():
    panel = Ensemble([voter("a", "CAR-04", 0.5), voter("b", "CAR-03", 0.5)])
    decision = panel.decide("Which carrier for SHP-1003?", {}, ALLOWED)
    assert decision.majority is None
    assert decision.weighted_share == 0.5 and not decision.quorum_reached
