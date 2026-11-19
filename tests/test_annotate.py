"""Annotation queue: priorities, one case per category, and two experts must agree."""

import pytest
from fastapi.testclient import TestClient

from sovereign_hq.core.seed import SeedData
from sovereign_hq.ops.annotate import AnnotationQueue
from sovereign_hq.ops.annotate_web import annotation_app


def case(case_id, message, problem, tag):
    return {
        "id": case_id,
        "user_message": message,
        "expected_behaviour": "Answer from the records only.",
        "problems": [problem],
        "tags": [tag],
    }


COLD = case("a" * 16, "Plan SHP-1003", "invented IDs: CAR-07", "hallucination")
SAME_KIND = case("b" * 16, "Plan SHP-1004", "invented IDs: CAR-09", "hallucination")
JUDGED = case("c" * 16, "Hello?", "judge overall 2.5", "quality")


def test_the_queue_puts_the_valuable_case_first_and_holds_back_duplicates(settings, tmp_path):
    queue = AnnotationQueue(tmp_path / "annotations.sqlite")
    seed = SeedData(settings.data_dir)
    assert queue.build([JUDGED, SAME_KIND, COLD], seed) == (2, 1)
    cases = queue.open_cases()
    assert [(c["case_id"][0], c["priority"]) for c in cases] == [("a", 13.5), ("c", 2.0)]
    assert queue.build([COLD, JUDGED], seed) == (0, 0)


def test_two_matching_votes_decide_and_the_web_page_records_votes(settings, tmp_path):
    queue = AnnotationQueue(tmp_path / "annotations.sqlite")
    queue.build([COLD, JUDGED], SeedData(settings.data_dir))
    assert queue.vote(COLD["id"], "alice", "up") == "open"
    assert queue.vote(COLD["id"], "bob", "down") == "open"
    client = TestClient(annotation_app(queue))
    answer = client.post("/vote", json={"case_id": COLD["id"], "annotator": "carol", "vote": "up"})
    assert answer.json() == {"case_id": COLD["id"], "status": "gold"}
    assert queue.vote(JUDGED["id"], "alice", "down") == "open"
    assert queue.vote(JUDGED["id"], "bob", "down") == "rejected"
    with pytest.raises(ValueError, match="not open"):
        queue.vote(COLD["id"], "dave", "down")
    assert queue.gold() == [COLD]
    assert "Plan SHP-1003" not in client.get("/").text  # decided cases leave the page
