"""Recall memory rules that need no Redis: safe search words and the semantic TTL."""

from sovereign_hq.memory.recall import DAY, RecallMemory, search_terms


def test_search_terms_keep_only_safe_useful_words():
    assert search_terms("What did I say about SHP-1003's vaccines?!") == "shp|1003|vaccines"
    assert search_terms("Is it?") == ""


def test_small_talk_expires_sooner_than_facts():
    recall = RecallMemory("redis://localhost:6379/0", ttl_days=30)
    assert recall.ttl_for("Thanks, that's all!") == DAY
    assert recall.ttl_for("Please book CAR-02 for SHP-1010.") == 30 * DAY
