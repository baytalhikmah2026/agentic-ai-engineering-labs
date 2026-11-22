"""Evolutionary maintenance: find hot paths, let an agent speed one up, keep it only if it pays.

Telemetry says where the time goes (span files from Module 7, and a profile of a real workload
with file and line numbers). The optimizer agent rewrites one hot function; the sandbox races the
original against the rewrite on the same input and checks both give the same answer. The change
is only worth proposing when the compute it saves repays the tokens it cost within a few days.
"""

import cProfile
import pstats
import random
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from sovereign_hq.healing.sandbox import SandboxResult

OPTIMIZER_SYSTEM = (
    "You are a performance engineer at Caravan Logistics. Rewrite the given Python function so it "
    "runs faster on large inputs and returns exactly the same result: same keys, same order, same "
    "rounding. Keep the same name and argument, use only the standard library, add no printing."
)
BENCH = """
import timeit

def bench(state):
    first = {entry}(state)
    second = candidate_{entry}(state)
    original = min(timeit.repeat(lambda: {entry}(state), number=1, repeat={repeat}))
    candidate = min(timeit.repeat(lambda: candidate_{entry}(state), number=1, repeat={repeat}))
    return {{"same": first == second, "original_ms": original * 1000,
             "candidate_ms": candidate * 1000}}
"""


class Rewrite(BaseModel):
    explanation: str = Field(max_length=300)
    code: str


@dataclass(frozen=True)
class HotSpot:
    name: str
    calls: int
    total_ms: float

    @property
    def mean_ms(self) -> float:
        return self.total_ms / self.calls if self.calls else 0.0


@dataclass(frozen=True)
class Benchmark:
    same: bool
    original_ms: float
    candidate_ms: float

    @property
    def speedup(self) -> float:
        return self.original_ms / self.candidate_ms if self.candidate_ms else 0.0


@dataclass
class Verdict:
    accept: bool
    daily_saving: float  # dollars of compute saved per day
    payback_days: float
    reasons: list[str] = field(default_factory=list)


def span_hotspots(spans: list[dict[str, Any]], top: int = 5) -> list[HotSpot]:
    """Where the agents spend their time, by span name: total time first."""
    totals: dict[str, list[float]] = {}
    for span in spans:
        totals.setdefault(span["name"], []).append(span["duration_ms"])
    spots = [HotSpot(name, len(times), sum(times)) for name, times in totals.items()]
    return sorted(spots, key=lambda spot: -spot.total_ms)[:top]


def profile_hotspots(func: Callable[..., Any], *args: Any, top: int = 5) -> list[HotSpot]:
    """Profile one run of a workload; our own functions, with file and line, slowest first."""
    profiler = cProfile.Profile()
    profiler.runcall(func, *args)
    spots = []
    for (filename, line, name), row in pstats.Stats(profiler).stats.items():
        calls, cumulative = row[1], row[3]
        if "sovereign_hq" in filename:
            spots.append(HotSpot(f"{Path(filename).name}:{line} {name}", calls, cumulative * 1000))
    return sorted(spots, key=lambda spot: -spot.total_ms)[:top]


def make_quotes(shipments: list[dict[str, str]], count: int = 3000, seed: int = 7) -> list[dict]:
    """A realistic quote history built from the seed shipments: same seed, same history."""
    rng = random.Random(seed)
    quotes = []
    for _ in range(count):
        row = rng.choice(shipments)
        weight = round(float(row["weight_kg"]) * rng.uniform(0.5, 1.5), 1)
        quotes.append(
            {
                "origin": row["origin"],
                "destination": row["destination"],
                "weight_kg": weight,
                "price": round(weight * rng.uniform(0.15, 0.9), 2),
            }
        )
    return quotes


def propose_rewrite(llm: Any, source: str) -> tuple[Rewrite, int, int]:
    """Ask the optimizer agent for a faster version; also return the tokens it took."""
    messages = [
        {"role": "system", "content": OPTIMIZER_SYSTEM},
        {"role": "user", "content": f"Make this function faster:\n```python\n{source}```"},
    ]
    reply = llm.chat(messages, format=Rewrite.model_json_schema())
    return Rewrite.model_validate_json(reply.text), reply.prompt_tokens, reply.completion_tokens


def benchmark(
    run: Callable[[str, str, dict[str, Any]], SandboxResult],
    original: str,
    candidate: str,
    entry: str,
    state: dict[str, Any],
    repeat: int = 5,
) -> Benchmark:
    """Race both versions on the same input in the sandbox; best of `repeat` runs each."""
    renamed = re.sub(rf"\bdef {entry}\(", f"def candidate_{entry}(", candidate, count=1)
    code = original + "\n" + renamed + "\n" + BENCH.format(entry=entry, repeat=repeat)
    result = run(code, "bench", state)
    if not result.ok or result.output is None:
        raise RuntimeError(f"benchmark failed: {result.error.splitlines()[-1:]}")
    out = result.output
    return Benchmark(bool(out["same"]), float(out["original_ms"]), float(out["candidate_ms"]))


def cost_benefit(
    bench: Benchmark,
    token_cost: float,
    calls_per_day: int,
    cpu_dollars_per_hour: float,
    max_payback_days: float = 30.0,
    min_speedup: float = 1.2,
) -> Verdict:
    """Keep a rewrite only if it's correct, clearly faster, and repays its tokens in time."""
    saved_seconds = max(bench.original_ms - bench.candidate_ms, 0) / 1000 * calls_per_day
    daily_saving = saved_seconds / 3600 * cpu_dollars_per_hour
    payback = token_cost / daily_saving if daily_saving > 0 else float("inf")
    reasons = []
    if not bench.same:
        reasons.append("the rewrite gives different results")
    if bench.speedup < min_speedup:
        reasons.append(f"only {bench.speedup:.2f}x faster (need {min_speedup}x)")
    if payback > max_payback_days:
        limit = f"{max_payback_days:g}"
        reasons.append(f"tokens would take {payback:,.0f} days to pay back (max {limit})")
    return Verdict(not reasons, daily_saving, payback, reasons)
