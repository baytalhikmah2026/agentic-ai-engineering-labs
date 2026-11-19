"""Drift: a window compared with itself is stable; a shifted window raises the rollback signal."""

import json

from sovereign_hq.ops.drift import Window, compare_windows, write_rollback_signal


def embed(texts):
    """A tiny stand-in for the embedding model: carrier answers point one way, others another."""
    return [[1.0, 0.0] if "CAR-" in text else [0.0, 1.0] for text in texts]


BASELINE = Window(
    "sim-a.jsonl",
    ["answered"] * 4,
    ["Use CAR-03.", "Use CAR-04 for this one.", "CAR-03 fits.", "Book CAR-05 next."],
)


def test_a_window_compared_with_itself_is_stable():
    report = compare_windows(BASELINE, BASELINE, embed)
    assert (report.kl, report.psi_length, report.semantic) == (0.0, 0.0, 0.0)
    assert report.alarms == [] and not report.rollback


def test_a_shifted_window_raises_every_alarm_and_the_rollback_signal(tmp_path):
    current = Window(
        "sim-b.jsonl",
        ["answered", "answered", "stopped", "stopped"],
        ["Use CAR-03.", "CAR-04.", "Stopped after 8 steps.", "Stopped after 8 steps."],
    )
    report = compare_windows(BASELINE, current, embed)
    assert report.kl > 4 and report.semantic == 0.293
    assert [alarm.split(":")[0] for alarm in report.alarms] == [
        "behaviour drift",
        "meaning drift",
        "erratic",
    ]
    signal = json.loads(write_rollback_signal(tmp_path, report).read_text(encoding="utf-8"))
    assert signal["action"] == "rollback_to_baseline" and signal["current"] == "sim-b.jsonl"
