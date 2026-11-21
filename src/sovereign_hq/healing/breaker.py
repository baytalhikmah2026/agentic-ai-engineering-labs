"""Circuit breakers: stop calling a failing service, answer safely, test before switching back on.

Closed: calls go through and their results are remembered for `window` seconds. When at least
`min_calls` results are known and the share of failures reaches `failure_rate`, the breaker opens.
Open: calls are blocked at once (the fallback answers) until `cooldown` seconds have passed.
Half-open: one trial call is let through. Success closes the breaker, failure opens it again.
"""

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

State = Literal["closed", "open", "half_open"]


class CircuitOpen(RuntimeError):
    """The breaker is open: the call was blocked without reaching the service."""


@dataclass(frozen=True)
class Transition:
    at: float
    breaker: str
    old: str
    new: str
    reason: str


class SimClock:
    """A clock we move by hand, so a 40-second outage can be replayed in a blink."""

    def __init__(self, now: float = 0.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class CircuitBreaker:
    def __init__(
        self,
        name: str,
        failure_rate: float = 0.5,
        window: float = 30.0,
        min_calls: int = 4,
        cooldown: float = 10.0,
        clock: Callable[[], float] = time.monotonic,
        on_change: Callable[[Transition], None] | None = None,
    ) -> None:
        self.name = name
        self.failure_rate = failure_rate
        self.window = window
        self.min_calls = min_calls
        self.cooldown = cooldown
        self.clock = clock
        self.on_change = on_change
        self.results: deque[tuple[float, bool]] = deque()  # (time, worked) inside the window
        self.opened_at = 0.0
        self.trial_running = False
        self._state: State = "closed"
        self.transitions: list[Transition] = []

    @property
    def state(self) -> State:
        """The current state; an open breaker becomes half-open once the cooldown is over."""
        if self._state == "open" and self.clock() - self.opened_at >= self.cooldown:
            self._move("half_open", f"cooldown of {self.cooldown:g} s is over")
        return self._state

    def _move(self, new: State, reason: str) -> None:
        change = Transition(self.clock(), self.name, self._state, new, reason)
        self._state = new
        self.transitions.append(change)
        if self.on_change:
            self.on_change(change)

    def _forget_old(self) -> None:
        while self.results and self.clock() - self.results[0][0] > self.window:
            self.results.popleft()

    def failure_share(self) -> float:
        self._forget_old()
        if not self.results:
            return 0.0
        return sum(1 for _, worked in self.results if not worked) / len(self.results)

    def allow(self) -> bool:
        """May a call go through now? In half-open, only one trial at a time."""
        state = self.state
        if state == "closed":
            return True
        if state == "half_open" and not self.trial_running:
            self.trial_running = True
            return True
        return False

    def record(self, worked: bool) -> None:
        if self._state == "half_open":
            self.trial_running = False
            if worked:
                self.results.clear()  # a fresh start after recovery
                self._move("closed", "trial call worked")
            else:
                self.opened_at = self.clock()
                self._move("open", "trial call failed")
            return
        self.results.append((self.clock(), worked))
        share = self.failure_share()
        if len(self.results) >= self.min_calls and share >= self.failure_rate:
            self.opened_at = self.clock()
            self._move("open", f"{share:.0%} of {len(self.results)} calls failed")

    def call(
        self,
        func: Callable[..., Any],
        *args: Any,
        fallback: Callable[..., Any] | None = None,
        **kwargs: Any,
    ) -> Any:
        """Call through the breaker; when blocked or failed, use the fallback if there is one."""
        if not self.allow():
            if fallback is None:
                raise CircuitOpen(f"{self.name} is open")
            return fallback(*args, **kwargs)
        try:
            result = func(*args, **kwargs)
        except Exception:
            self.record(False)
            if fallback is None:
                raise
            return fallback(*args, **kwargs)
        self.record(True)
        return result


class FlakyCarrierAPI:
    """A pretend carrier API that is down between two moments of the clock."""

    def __init__(self, clock: Callable[[], float], outage: tuple[float, float]) -> None:
        self.clock = clock
        self.outage = outage
        self.calls = 0

    def quote(self, shipment_id: str) -> dict[str, Any]:
        self.calls += 1
        start, end = self.outage
        if start <= self.clock() < end:
            raise ConnectionError("carrier API unavailable")
        return {"shipment_id": shipment_id, "carrier_id": "CAR-03", "price": 1260.5, "stale": False}


def stale_quote(shipment_id: str) -> dict[str, Any]:
    """Graceful degradation: the last known price, clearly marked as not fresh."""
    return {"shipment_id": shipment_id, "carrier_id": "CAR-03", "price": 1260.5, "stale": True}
