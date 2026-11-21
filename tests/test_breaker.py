"""Circuit breaker: trips on a failure share, blocks while open, tests one call before closing."""

import pytest

from sovereign_hq.healing.breaker import CircuitBreaker, CircuitOpen, SimClock


def broken() -> str:
    raise ConnectionError("down")


def working() -> str:
    return "fresh"


def test_trips_at_the_threshold_blocks_while_open_and_closes_after_a_good_trial():
    clock = SimClock()
    breaker = CircuitBreaker("api", failure_rate=0.5, min_calls=4, cooldown=10, clock=clock)
    for _ in range(3):
        with pytest.raises(ConnectionError):
            breaker.call(broken)
    assert breaker.state == "closed"  # three calls are fewer than min_calls
    with pytest.raises(ConnectionError):
        breaker.call(broken)
    assert breaker.state == "open"
    with pytest.raises(CircuitOpen):
        breaker.call(working)  # blocked: the service is not even asked
    assert breaker.call(working, fallback=lambda: "stale") == "stale"
    clock.advance(10)
    assert breaker.state == "half_open"
    assert breaker.call(working) == "fresh"
    assert breaker.state == "closed"
    assert [change.new for change in breaker.transitions] == ["open", "half_open", "closed"]


def test_a_failed_trial_reopens_and_old_results_leave_the_window():
    clock = SimClock()
    breaker = CircuitBreaker("api", min_calls=4, window=30, cooldown=10, clock=clock)
    for _ in range(4):
        breaker.call(broken, fallback=lambda: "stale")
    clock.advance(10)
    assert breaker.call(broken, fallback=lambda: "stale") == "stale"  # the trial failed
    assert breaker.state == "open" and breaker.transitions[-1].reason == "trial call failed"
    clock.advance(10)
    breaker.call(working)  # a good trial closes it and starts a fresh window
    for _ in range(3):
        breaker.call(working)
    clock.advance(31)  # those good results are now older than the window
    for _ in range(3):
        breaker.call(broken, fallback=lambda: "stale")
    assert breaker.state == "closed"  # only 3 recent results: not enough to judge
