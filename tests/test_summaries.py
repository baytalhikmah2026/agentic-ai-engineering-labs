"""Summary drift: the auditor and re-anchoring from the raw records."""

from helpers import FakeLLM

from sovereign_hq.memory.sessions import SessionStore
from sovereign_hq.memory.summaries import (
    SummaryFact,
    SummaryStore,
    ThreadSummary,
    audit,
    audit_and_reanchor,
)

RAW = [
    ("user", "Which carriers could take SHP-1003?"),
    ("assistant", "CAR-03, CAR-04 and CAR-06 have cooled transport."),
    ("assistant", "ColdChain Air (CAR-03) is on time 97% of the time."),
]


def records() -> list[dict]:
    return [{"seq": n, "role": role, "content": text} for n, (role, text) in enumerate(RAW, 1)]


def test_auditor_flags_claims_the_source_does_not_support():
    summary = ThreadSummary(
        summary="Anna compared cooled carriers.",
        facts=[
            SummaryFact(claim="CAR-03, CAR-04 and CAR-06 offer cooled transport.", source_seq=2),
            SummaryFact(claim="CAR-03 is on time 99% of the time.", source_seq=3),
        ],
    )
    result = audit(summary, records())
    assert result.drift == 0.5
    assert result.unsupported == ["CAR-03 is on time 99% of the time."]


def test_drifted_summary_is_rebuilt_from_raw_records(settings):
    sessions, store = SessionStore(settings.state_db), SummaryStore(settings.state_db)
    thread = sessions.open_thread("anna")
    for role, text in RAW:
        sessions.append(thread.thread_id, role, text)
    bent = SummaryFact(claim="CAR-03 is on time 99% of the time.", source_seq=3)
    store.save(thread.thread_id, 3, ThreadSummary(summary="Old summary.", facts=[bent]), 0.0)
    fixed = {
        "summary": "Anna compared cooled carriers for SHP-1003.",
        "facts": [{"claim": "CAR-03 is on time 97% of the time.", "source_seq": 3}],
    }
    result, fresh = audit_and_reanchor(
        FakeLLM([fixed]), store, thread.thread_id, sessions.records(thread.thread_id), 0.1
    )
    assert result.drift == 1.0
    assert fresh is not None and (fresh.version, fresh.drift) == (2, 0.0)
