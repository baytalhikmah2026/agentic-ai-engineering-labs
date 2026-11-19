"""Issue clustering: similar failures land in one group, odd ones are noise, trends are tracked."""

from helpers import FakeLLM

from sovereign_hq.ops.clusters import (
    NOISE,
    find_groups,
    make_clusters,
    normalise,
    summarize,
    trends,
)
from sovereign_hq.ops.curate import Failure

INVENTED = [[1.0, 0.02 * n, 0.0] for n in range(4)]  # four failures that look alike
LEAKED = [[0.6, 0.8, 0.02 * n] for n in range(4)]  # four of another kind, not far away
ODD = [[0.0, 0.0, 1.0]]  # one far from both


def failures(count: int) -> list[Failure]:
    return [Failure("sim", f"message {n}", f"answer {n}", ["invented IDs"]) for n in range(count)]


def test_hdbscan_finds_the_two_groups_and_leaves_the_odd_failure_out():
    matrix = normalise(INVENTED + LEAKED + ODD)
    labels = find_groups(matrix, "hdbscan")
    assert len(set(labels[:4])) == 1 and len(set(labels[4:8])) == 1
    assert labels[0] != labels[4] and labels[8] == NOISE
    kmeans = find_groups(matrix, "kmeans", k=3)
    assert len(set(kmeans.tolist())) == 3
    clusters = make_clusters(failures(9), matrix, labels)
    assert [len(cluster.members) for cluster in clusters] == [4, 4]


def test_one_bug_report_per_group_and_the_trend_against_the_last_run():
    matrix = normalise(INVENTED + LEAKED + ODD)
    clusters = make_clusters(failures(9), matrix, find_groups(matrix, "hdbscan"))
    report = {
        "title": "Dana invents carrier IDs",
        "symptom": "Carrier IDs that are not in the records.",
        "likely_cause": "The prompt does not insist on the list_carriers result.",
        "suggested_fix": "Answer only with IDs returned by list_carriers.",
        "severity": "high",
    }
    llm = FakeLLM([report])
    clusters[0].report = summarize(llm, clusters[0])
    assert clusters[0].title == "Dana invents carrier IDs"
    assert "4 failures look alike" in llm.calls[0][-1]["content"]
    previous = [
        {"title": "Dana invents carrier IDs", "size": 2, "centroid": clusters[0].centroid},
        {"title": "Old timeout issue", "size": 5, "centroid": [0.0, 0.0, 1.0]},
    ]
    rows, gone = trends(clusters, previous)
    changes = [(row.size, row.before, row.change) for row in rows]
    assert changes == [(4, 2, "growing"), (4, 0, "new")]
    assert gone == ["Old timeout issue"]
