"""The diagnostic engine: rules catch the clear cases, the model only the unclear ones."""

from helpers import FakeLLM

from sovereign_hq.healing.classify import FailureEvent, classify, schema_drift

CONTRACT = {"carrier_id": "str", "price": "float", "transit_days": "int"}
CONTRACTS = {"carrier_quote": CONTRACT}
KNOWN = {"SHP-1001", "CAR-03"}


def event(**fields) -> FailureEvent:
    base = {"id": "F-1", "source": "carrier_quote", "message": "failed"}
    return FailureEvent(**(base | fields))


def test_rules_sort_rate_limits_drift_and_hallucinations():
    assert classify(event(status_code=429), CONTRACTS, KNOWN).route == "backoff-and-retry"
    payload = {"carrier_id": "CAR-03", "price_eur": 99.0, "transit_days": "4"}
    assert schema_drift(CONTRACT, payload) == [
        "missing price",
        "new price_eur",
        "transit_days int -> str",
    ]
    drift = classify(event(payload=payload), CONTRACTS, KNOWN)
    assert drift.failure_class == "schema_drift" and drift.decided_by == "rules"
    answer = "SHP-1001 goes with CAR-17."
    invented = classify(event(source="dispatcher", answer=answer), CONTRACTS, KNOWN)
    assert invented.failure_class == "hallucination" and "CAR-17" in invented.reason
    fine = {"carrier_id": "CAR-03", "price": 99.0, "transit_days": 4}
    assert classify(event(payload=fine), CONTRACTS, KNOWN).failure_class == "unknown"


def test_the_model_decides_only_what_no_rule_knows():
    llm = FakeLLM([{"failure_class": "timeout", "reason": "slow carrier", "confidence": 0.6}])
    unclear = event(message="the customer waited a long time")
    diagnosis = classify(unclear, CONTRACTS, KNOWN, llm)
    assert (diagnosis.failure_class, diagnosis.decided_by) == ("timeout", "model")
    assert diagnosis.route == "retry-later"
    classify(event(status_code=429), CONTRACTS, KNOWN, llm)
    assert len(llm.calls) == 1  # the rate limit never reached the model
