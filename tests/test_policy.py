"""The policy enforcement point: allow the routine, review the unusual, block the forbidden."""

from datetime import UTC, datetime, timedelta

from sovereign_hq.commerce.policy import PaymentContext, PaymentPolicy, decide, history_facts

POLICY = PaymentPolicy.load()


def test_routine_unusual_and_risky_payments():
    routine = PaymentContext(
        merchant="nordfreight", amount=1775.0, currency="EUR", merchant_seen_before=True
    )
    assert decide(routine, POLICY).outcome == "allow"  # 20 points: above 1500 only
    night = routine.model_copy(update={"merchant_seen_before": False, "human_present": False})
    unusual = decide(night, POLICY)
    assert (unusual.outcome, unusual.score) == ("review", 60)
    burst = night.model_copy(update={"payments_last_hour": 4, "hour_utc": 2})
    risky = decide(burst, POLICY)
    assert (risky.outcome, risky.score) == ("block", 95)
    assert risky.reasons[-1] == "risk +25: 3 or more payments in the last hour"


def test_hard_rules_block_whatever_the_score_and_history_is_read():
    stranger = PaymentContext(
        merchant="cheapfreight",
        amount=90.0,
        currency="USD",
        merchant_seen_before=True,
        chain_problems=["intent: expired"],
    )
    decision = decide(stranger, POLICY)
    assert decision.outcome == "block"
    assert decision.reasons == [
        "chain: intent: expired",
        "merchant: cheapfreight is not on the allowed list",
        "currency: USD is not allowed",
    ]
    now = datetime.now(UTC)
    ledger = {
        "pm-1": {"merchant": "nordfreight", "history": [["authorized", now.isoformat()]]},
        "pm-2": {
            "merchant": "nordfreight",
            "history": [["authorized", (now - timedelta(hours=3)).isoformat()]],
        },
    }
    assert history_facts(ledger, "nordfreight", now) == (True, 1)
    assert history_facts(ledger, "cheapfreight", now) == (False, 1)
