"""Drift detection: is the agent behaving differently now than in a trusted earlier run?

A window is one simulation file (Lab 64). We compare a baseline window with a current one in
four ways: what the agent did (KL divergence over outcome categories), how long it talked (PSI
over answer lengths), what it said (distance between the average meaning vectors of the answers)
and how erratic it became (entropy of the outcomes). Too much drift raises a rollback signal.
"""

import json
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

OUTCOMES = ("answered", "answered_with_problem", "paused_for_approval", "stopped")
DRIFT_LIMIT = 0.15  # above this KL divergence or semantic distance, raise the rollback signal
ENTROPY_JUMP = 0.5  # bits: a sudden rise in outcome entropy means erratic behaviour
EPSILON = 1e-4  # keeps empty categories from dividing by zero


@dataclass(frozen=True)
class Window:
    source: str
    outcomes: list[str]
    answers: list[str]


def outcome(status: str, problems: list[str]) -> str:
    if status == "stopped":
        return "stopped"
    if status == "awaiting_approval":
        return "paused_for_approval"
    return "answered_with_problem" if problems else "answered"


def load_window(path: Path) -> Window:
    """One simulation file as a window of behaviour."""
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return Window(
        path.name,
        [outcome(row["status"], row["problems"]) for row in rows],
        [row["answer"] for row in rows],
    )


def distribution(outcomes: list[str]) -> np.ndarray:
    """Share of each outcome category, smoothed so that no share is exactly zero."""
    counts = Counter(outcomes)
    raw = np.array([counts[name] for name in OUTCOMES], dtype=float) + EPSILON
    return raw / raw.sum()


def kl_divergence(current: np.ndarray, baseline: np.ndarray) -> float:
    """KL(current || baseline): how surprising today's behaviour is if you expect the baseline."""
    return float(np.sum(current * np.log(current / baseline)))


def entropy_bits(shares: np.ndarray) -> float:
    """Shannon entropy in bits: 0 when the agent always does the same thing."""
    return float(-np.sum(shares * np.log2(shares)))


def psi(baseline: list[float], current: list[float], bins: int = 5) -> float:
    """Population Stability Index over answer lengths, with bins cut at the baseline quantiles."""
    cuts = np.quantile(baseline, np.linspace(0, 1, bins + 1)[1:-1])  # the inner bin edges

    def shares(values: list[float]) -> np.ndarray:
        counts = np.bincount(np.searchsorted(cuts, values, side="right"), minlength=bins)
        return counts / len(values) + EPSILON

    expected, actual = shares(baseline), shares(current)
    return float(np.sum((actual - expected) * np.log(actual / expected)))


def semantic_distance(baseline: list[list[float]], current: list[list[float]]) -> float:
    """1 - cosine similarity of the two windows' average answer vectors (0 = same meaning)."""
    a = np.mean(np.array(baseline), axis=0)
    b = np.mean(np.array(current), axis=0)
    return float(1 - np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))


@dataclass(frozen=True)
class DriftReport:
    baseline: str
    current: str
    kl: float
    psi_length: float
    semantic: float
    entropy_before: float
    entropy_now: float
    alarms: list[str]

    @property
    def rollback(self) -> bool:
        return bool(self.alarms)


def compare_windows(
    baseline: Window, current: Window, embed: Callable[[list[str]], list[list[float]]]
) -> DriftReport:
    before, now = distribution(baseline.outcomes), distribution(current.outcomes)
    lengths = [[float(len(text.split())) for text in w.answers] for w in (baseline, current)]
    report = DriftReport(
        baseline.source,
        current.source,
        kl=round(kl_divergence(now, before), 3),
        psi_length=round(psi(lengths[0], lengths[1]), 3),
        semantic=round(semantic_distance(embed(baseline.answers), embed(current.answers)), 3),
        entropy_before=round(entropy_bits(before), 3),
        entropy_now=round(entropy_bits(now), 3),
        alarms=[],
    )
    if report.kl > DRIFT_LIMIT:
        report.alarms.append(f"behaviour drift: KL {report.kl} > {DRIFT_LIMIT}")
    if report.semantic > DRIFT_LIMIT:
        report.alarms.append(f"meaning drift: distance {report.semantic} > {DRIFT_LIMIT}")
    if report.entropy_now - report.entropy_before > ENTROPY_JUMP:
        report.alarms.append(
            f"erratic: entropy {report.entropy_before} -> {report.entropy_now} bits"
        )
    return report


def write_rollback_signal(folder: Path, report: DriftReport) -> Path:
    """The signal a deployment tool (or Lab 78's registry) acts on: go back to the baseline."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "rollback_signal.json"
    signal = {"action": "rollback_to_baseline", **asdict(report)}
    path.write_text(json.dumps(signal, indent=2), encoding="utf-8")
    return path
