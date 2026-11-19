"""Human-not-present purchases: approved inside Dana's limits, refused outside them."""

from datetime import UTC, datetime, timedelta

from sovereign_hq.commerce.hnp import HnpGuard, HnpIntentMandate
from sovereign_hq.commerce.merchant import build_cart
from sovereign_hq.commerce.models import INTENT_MANDATE_DATA_KEY, IntentMandate
from sovereign_hq.commerce.signing import party_key, public_part, sign

NOW = datetime.now(UTC)


def stamp(hours: float) -> str:
    return (NOW + timedelta(hours=hours)).isoformat(timespec="seconds")


def setup(tmp_path, start_hours=-1.0):
    dana, nordfreight = party_key(tmp_path, "dana"), party_key(tmp_path, "nordfreight")
    intent = HnpIntentMandate(
        natural_language_description="Reefer slots Rotterdam to Milan overnight",
        merchants=["nordfreight"],
        intent_expiry=stamp(8),
        window_start=stamp(start_hours),
        max_total=2000.0,
        budget=3000.0,
        max_purchases=2,
    )
    token = sign(intent, dana, "dana", INTENT_MANDATE_DATA_KEY)
    guard = HnpGuard(tmp_path / "hnp_usage.json")
    return token, guard, nordfreight, (public_part(dana), public_part(nordfreight))


def test_purchases_inside_the_limits_and_each_limit_refusing(tmp_path):
    token, guard, nordfreight, keys = setup(tmp_path)

    def buy(slots):
        return guard.decide(token, build_cart({"REEFER-PALLET-RTM-MIL": slots}, nordfreight), *keys)

    first = buy(12)
    assert (first.approved, first.spent, first.purchases) == (True, 1740.0, 1)
    assert buy(14).reasons == [
        "amount: 2030.00 EUR is above the 2000.00 EUR limit",
        "budget: 2030.00 EUR needed, only 1260.00 EUR left",
    ]
    assert buy(9).reasons == ["budget: 1305.00 EUR needed, only 1260.00 EUR left"]
    second = buy(3)
    assert (second.approved, second.spent, second.purchases) == (True, 2175.0, 2)
    assert buy(1).reasons == ["count: all 2 purchases are used"]
    assert HnpGuard(tmp_path / "hnp_usage.json").usage  # the usage survives a restart


def test_ordinary_or_early_intents_cannot_buy_alone(tmp_path):
    token, guard, nordfreight, keys = setup(tmp_path, start_hours=2)
    cart = build_cart({"REEFER-PALLET-RTM-MIL": 2}, nordfreight)
    assert guard.decide(token, cart, *keys).reasons == [
        "time: the purchase window has not started yet"
    ]
    ordinary = IntentMandate(natural_language_description="Two slots", intent_expiry=stamp(8))
    dana_token = sign(ordinary, party_key(tmp_path, "dana"), "dana", INTENT_MANDATE_DATA_KEY)
    assert guard.decide(dana_token, cart, *keys).reasons == [
        "intent: not a human-not-present mandate"
    ]
