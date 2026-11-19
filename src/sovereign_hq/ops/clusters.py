"""Issue clustering: group silent failures by meaning, one bug report per group, trends over time.

Each failure becomes a vector (an embedding of what went wrong and what the agent said).
HDBSCAN finds dense groups by itself and leaves odd cases out as noise; K-Means always makes
exactly k groups. The model reads a few members of each group and writes one bug report, and each
run is compared with the last one to see which groups grow or shrink.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field
from sklearn.cluster import HDBSCAN, KMeans

from sovereign_hq.llm.structured import generate_structured
from sovereign_hq.ops.curate import Failure

NOISE = -1  # HDBSCAN's label for a failure that fits no group
SAME_ISSUE = 0.85  # centroid similarity that counts as "the same group as last run"
REPORT_SYSTEM = (
    "You are a senior engineer at Caravan Logistics. You read groups of similar failures of the "
    "AI agents and write one short, concrete bug report per group, based only on the examples."
)


class BugReport(BaseModel):
    title: str = Field(min_length=5, max_length=80)
    symptom: str = Field(max_length=300)
    likely_cause: str = Field(max_length=300)
    suggested_fix: str = Field(max_length=300)
    severity: Literal["low", "medium", "high"]


@dataclass
class Cluster:
    label: int
    members: list[Failure]
    centroid: list[float]
    report: BugReport | None = None

    @property
    def title(self) -> str:
        return self.report.title if self.report else f"group {self.label}"


def failure_text(failure: Failure) -> str:
    """What we embed: what went wrong, then what the agent said."""
    return f"Problems: {'; '.join(failure.problems)}\nAnswer: {failure.answer[:400]}"


def normalise(vectors: list[list[float]]) -> np.ndarray:
    """Scale every vector to length 1, so distance follows meaning, not text length."""
    matrix = np.array(vectors, dtype=float)
    return matrix / np.linalg.norm(matrix, axis=1, keepdims=True)


def find_groups(matrix: np.ndarray, method: str = "hdbscan", k: int = 5) -> np.ndarray:
    """One group label per failure; -1 is noise (HDBSCAN only)."""
    if method == "kmeans":
        return KMeans(n_clusters=min(k, len(matrix)), n_init=10, random_state=7).fit_predict(matrix)
    return HDBSCAN(min_cluster_size=3).fit_predict(matrix)


def make_clusters(failures: list[Failure], matrix: np.ndarray, labels: np.ndarray) -> list[Cluster]:
    """Collect the members of each group and its centre, biggest group first."""
    clusters = []
    for label in sorted(set(labels.tolist()) - {NOISE}):
        index = np.flatnonzero(labels == label)
        centre = matrix[index].mean(axis=0)
        centre = centre / np.linalg.norm(centre)
        clusters.append(Cluster(label, [failures[i] for i in index], centre.tolist()))
    return sorted(clusters, key=lambda cluster: (-len(cluster.members), cluster.label))


def summarize(llm: Any, cluster: Cluster, samples: int = 6) -> BugReport:
    """One bug report for the whole group, written from a few of its members."""
    examples = [
        f"- user: {failure.message[:200]} | agent: {failure.answer[:200]} "
        f"| problems: {'; '.join(failure.problems)}"
        for failure in cluster.members[:samples]
    ]
    question = (
        f"{len(cluster.members)} failures look alike. Here are {len(examples)} of them:\n"
        + "\n".join(examples)
        + "\nWrite one bug report for the whole group."
    )
    messages = [
        {"role": "system", "content": REPORT_SYSTEM},
        {"role": "user", "content": question},
    ]
    return generate_structured(llm, messages, BugReport)


@dataclass(frozen=True)
class Trend:
    title: str
    size: int
    before: int  # its size in the last run; 0 = a new group

    @property
    def change(self) -> str:
        if self.before == 0:
            return "new"
        if self.size == self.before:
            return "steady"
        return "growing" if self.size > self.before else "shrinking"


def trends(
    clusters: list[Cluster], previous: list[dict[str, Any]]
) -> tuple[list[Trend], list[str]]:
    """Match each group with the most similar group of the last run; list the groups now gone."""
    used: set[int] = set()
    rows = []
    for cluster in clusters:
        best, best_similarity = None, SAME_ISSUE
        for number, old in enumerate(previous):
            similarity = float(np.dot(cluster.centroid, old["centroid"]))
            if number not in used and similarity >= best_similarity:
                best, best_similarity = number, similarity
        before = 0
        if best is not None:
            used.add(best)
            before = previous[best]["size"]
        rows.append(Trend(cluster.title, len(cluster.members), before))
    gone = [old["title"] for number, old in enumerate(previous) if number not in used]
    return rows, gone


def save_run(path: Path, clusters: list[Cluster]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        {
            "title": cluster.title,
            "size": len(cluster.members),
            "severity": cluster.report.severity if cluster.report else None,
            "centroid": cluster.centroid,
        }
        for cluster in clusters
    ]
    path.write_text(json.dumps({"clusters": rows}), encoding="utf-8")


def last_run(folder: Path) -> list[dict[str, Any]]:
    """The groups of the newest saved run, or none."""
    runs = sorted(folder.glob("clusters-*.json"))
    if not runs:
        return []
    return json.loads(runs[-1].read_text(encoding="utf-8"))["clusters"]
