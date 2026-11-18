"""Parallel branches: meaning hashes, merging rules, and syncing on the heartbeat."""

import asyncio

from sovereign_hq.orchestration.parallel import (
    Branch,
    Finding,
    ParallelSession,
    SharedBoard,
    meaning_hash,
)


def test_same_meaning_agrees_and_conflicts_are_resolved_by_confidence():
    assert meaning_hash("CAR-04 Polar Trucks") == meaning_hash("polar trucks (car-04)")
    board = SharedBoard()
    assert board.write(Finding("carrier", "CAR-04 Polar Trucks", 0.6), "route") == "new"
    assert board.write(Finding("carrier", "polar trucks (CAR-04)", 0.5), "risk") == "agrees"
    assert board.write(Finding("carrier", "CAR-03 ColdChain Air", 0.9), "speed") == "replaced"
    assert board.write(Finding("carrier", "CAR-06", 0.4), "cost") == "kept"
    entry = board.entries["carrier"]
    assert entry.finding.value == "CAR-03 ColdChain Air"
    assert entry.conflicts == ["route: CAR-04 Polar Trucks", "cost: CAR-06 (0.40)"]


def test_branches_pull_each_others_findings_on_the_next_beat():
    seen: dict[str, list[dict]] = {"route": [], "customs": []}

    def route(task, known):
        seen["route"].append(dict(known))
        return [Finding("route", "Antwerp to Riyadh by road", 0.8)]

    def customs(task, known):
        seen["customs"].append(dict(known))
        return [Finding("documents", "SFDA import permit", 0.9)]

    branches = [
        Branch("route", ["first look", "second look"], route),
        Branch("customs", ["first look", "second look"], customs),
    ]
    session = ParallelSession(branches, SharedBoard(), beat_seconds=0.05)
    asyncio.run(session.run())
    assert seen["route"][0] == {}
    assert seen["route"][1]["documents"] == "SFDA import permit"
    assert session.board.snapshot()["route"] == "Antwerp to Riyadh by road"
