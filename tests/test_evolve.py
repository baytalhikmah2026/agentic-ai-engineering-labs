"""Evolutionary maintenance: find the hot path, race a rewrite, keep it only if it pays."""

from sovereign_hq.healing.evolve import (
    Benchmark,
    benchmark,
    cost_benefit,
    make_quotes,
    profile_hotspots,
    span_hotspots,
)
from sovereign_hq.healing.heal import function_source
from sovereign_hq.healing.jobs import lane_report
from sovereign_hq.healing.sandbox import SandboxResult

SHIPMENTS = [
    {"origin": "Rotterdam NL", "destination": "Dubai AE", "weight_kg": "420"},
    {"origin": "Hamburg DE", "destination": "Istanbul TR", "weight_kg": "1850"},
]
FAST = '''def lane_report(state):
    totals = {}
    for quote in state["quotes"]:
        lane = f"{quote['origin']} -> {quote['destination']}"
        totals.setdefault(lane, []).append(quote["price"] / quote["weight_kg"])
    return {"lanes": {lane: round(sum(p) / len(p), 4) for lane, p in totals.items()}}
'''


def local_run(code: str, entry: str, state: dict) -> SandboxResult:
    """A stand-in for the Docker sandbox, with the same postponed type hints."""
    namespace: dict = {}
    exec("from __future__ import annotations\n" + code, namespace)
    return SandboxResult(True, namespace[entry](state), "")


def test_hot_spots_come_from_traces_and_from_the_profile():
    spans = [
        {"name": "llm.chat", "duration_ms": 800.0},
        {"name": "tool.find_shipment", "duration_ms": 30.0},
        {"name": "llm.chat", "duration_ms": 700.0},
    ]
    top = span_hotspots(spans)[0]
    assert (top.name, top.calls, top.total_ms, top.mean_ms) == ("llm.chat", 2, 1500.0, 750.0)
    state = {"quotes": make_quotes(SHIPMENTS, count=200)}
    assert "lane_report" in profile_hotspots(lane_report, state)[0].name


def test_a_correct_faster_rewrite_is_kept_and_a_wrong_or_costly_one_is_not():
    state = {"quotes": make_quotes(SHIPMENTS, count=200)}
    race = benchmark(local_run, function_source(lane_report), FAST, "lane_report", state, repeat=1)
    assert race.same
    wrong = FAST.replace("round(sum(p) / len(p), 4)", "round(max(p), 4)")
    assert not benchmark(local_run, function_source(lane_report), wrong, "lane_report", state).same
    fast = Benchmark(same=True, original_ms=40.0, candidate_ms=2.0)
    kept = cost_benefit(fast, token_cost=0.0001, calls_per_day=5000, cpu_dollars_per_hour=0.05)
    assert kept.accept and kept.payback_days < 1
    rare = cost_benefit(fast, token_cost=0.0001, calls_per_day=1, cpu_dollars_per_hour=0.05)
    assert not rare.accept and "days to pay back" in rare.reasons[0]
