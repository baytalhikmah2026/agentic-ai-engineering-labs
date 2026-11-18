"""Conversation threads: ownership, order and pruning, without any model."""

import pytest

from sovereign_hq.memory.sessions import SessionStore, ThreadAccessError


def test_thread_belongs_to_its_user(settings):
    store = SessionStore(settings.state_db)
    thread = store.open_thread("anna")
    assert store.open_thread("anna", thread.thread_id) == thread
    with pytest.raises(ThreadAccessError):
        store.open_thread("bilal", thread.thread_id)


def test_messages_keep_their_order(settings):
    store = SessionStore(settings.state_db)
    thread = store.open_thread("anna")
    for n in range(3):
        store.append(thread.thread_id, "user", f"question {n}")
    history = store.history(thread.thread_id, max_tokens=1500)
    assert [m["content"] for m in history.messages] == ["question 0", "question 1", "question 2"]
    assert history.dropped == 0


def test_history_drops_oldest_messages_first(settings):
    store = SessionStore(settings.state_db)
    thread = store.open_thread("anna")
    for n in range(10):
        store.append(thread.thread_id, "user", f"{n} " + "x" * 400)
    history = store.history(thread.thread_id, max_tokens=300)
    assert history.dropped == 8
    assert history.messages[0]["content"].startswith("8 ")
