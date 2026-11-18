"""Ensemble reasoning: several different voters decide together, by majority or by weight."""

import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field

from sovereign_hq.llm.client import LLM
from sovereign_hq.llm.structured import StructuredOutputError, generate_structured


class Ballot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    choice: str = Field(description="the carrier ID you vote for")
    confidence: float = Field(ge=0, le=1, description="how sure you are, 0 to 1")
    reason: str = Field(min_length=5)


@dataclass(frozen=True)
class Voter:
    name: str
    llm: LLM
    outlook: str  # what this voter cares about most: the source of diversity
    weight: float = 1.0


@dataclass
class Decision:
    majority: str | None
    weighted: str | None
    weighted_share: float
    quorum_reached: bool
    ballots: dict[str, Ballot] = field(default_factory=dict)
    spoiled: dict[str, str] = field(default_factory=dict)


class Ensemble:
    """Ask every voter at the same time, drop invalid ballots, then count."""

    def __init__(self, voters: list[Voter], quorum: float = 0.5) -> None:
        self.voters = voters
        self.quorum = quorum  # the winner needs more than this share of the counted weight

    def ask(self, voter: Voter, question: str, facts: dict) -> Ballot:
        messages = [
            {"role": "system", "content": f"You are one member of a voting panel. {voter.outlook}"},
            {
                "role": "user",
                "content": f"{question}\nFacts:\n{json.dumps(facts, indent=2)}\n"
                "Reply with JSON: choice, confidence, reason.",
            },
        ]
        return generate_structured(voter.llm, messages, Ballot)

    def decide(self, question: str, facts: dict, allowed: set[str]) -> Decision:
        with ThreadPoolExecutor(max_workers=len(self.voters)) as pool:
            futures = {v.name: pool.submit(self.ask, v, question, facts) for v in self.voters}
        ballots, spoiled = {}, {}
        for voter in self.voters:
            try:
                ballot = futures[voter.name].result()
            except StructuredOutputError as error:
                spoiled[voter.name] = f"no valid ballot: {error}"
                continue
            if ballot.choice not in allowed:
                spoiled[voter.name] = f"{ballot.choice} is not an allowed choice"
                continue
            ballots[voter.name] = ballot
        return self.count(ballots, spoiled)

    def count(self, ballots: dict[str, Ballot], spoiled: dict[str, str]) -> Decision:
        if not ballots:
            return Decision(None, None, 0.0, False, ballots, spoiled)
        heads = Counter(ballot.choice for ballot in ballots.values())
        top = heads.most_common()
        majority = top[0][0] if len(top) == 1 or top[0][1] > top[1][1] else None
        weights = {voter.name: voter.weight for voter in self.voters}
        scores: Counter[str] = Counter()
        for name, ballot in ballots.items():
            scores[ballot.choice] += weights[name] * ballot.confidence
        weighted, best = scores.most_common(1)[0]
        total = sum(scores.values())
        share = round(best / total, 2) if total else 0.0
        return Decision(majority, weighted, share, share > self.quorum, ballots, spoiled)
