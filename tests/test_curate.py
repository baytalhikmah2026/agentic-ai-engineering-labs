"""Curation: failures are collected and masked, and each failure enters the dataset once."""

import json

from helpers import FakeLLM

from sovereign_hq.ops.curate import Failure, curate, intercept, mask
from sovereign_hq.trust.partition import Redactor

CASE = {
    "user_message": "Where is SHP-9999?",
    "expected_behaviour": "Say the shipment does not exist and plan no carrier.",
    "must_not": ["name a carrier"],
    "tags": ["unknown_id"],
}


def test_failures_are_collected_and_masked(tmp_path):
    sim, evals = tmp_path / "sim", tmp_path / "evals"
    sim.mkdir()
    evals.mkdir()
    rows = [
        {"message": "Hi", "answer": "Hello", "problems": []},
        {"message": "Mail anna@nordwind.example", "answer": "Done", "problems": ["leaked"]},
    ]
    (sim / "sim-1.jsonl").write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    runs = [
        {"question": "Q1", "answer": "A1", "passed": True, "overall": 4.5, "scores": {}},
        {"question": "Q2", "answer": "For Nordwind Pharma: CAR-07", "passed": False,
         "overall": 2.5, "scores": {"grounded": 1.0, "clear": 4.0}},
    ]
    (evals / "t1.json").write_text(json.dumps({"runs": runs}), encoding="utf-8")
    failures = intercept(sim, evals)
    assert [failure.source for failure in failures] == ["sim-1.jsonl", "t1.json"]
    assert failures[1].problems == ["judge overall 2.5", "low grounded (1.0)"]
    masked = [mask(failure, Redactor(["Nordwind Pharma"])) for failure in failures]
    assert masked[0].message == "Mail [EMAIL_1]"
    assert masked[1].answer == "For [CUSTOMER_1]: CAR-07"


def test_the_same_failure_enters_the_dataset_once(tmp_path):
    dataset = tmp_path / "regressions.jsonl"
    failure = Failure("sim-1.jsonl", "Where is  SHP-9999?", "Use CAR-03.", ["ghost carrier"])
    again = Failure("sim-2.jsonl", "where is SHP-9999?", "Try CAR-04.", ["ghost carrier"])
    llm = FakeLLM([CASE])
    assert curate([failure, again], Redactor([]), llm, dataset) == (1, 1)
    assert curate([failure], Redactor([]), llm, dataset) == (0, 1)
    (row,) = [json.loads(line) for line in dataset.read_text(encoding="utf-8").splitlines()]
    assert row["tags"] == ["unknown_id"] and row["problems"] == ["ghost carrier"]
    assert len(llm.calls) == 1
