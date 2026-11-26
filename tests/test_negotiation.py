"""PROBE and BID: the carrier's bid logic, signed offers, and no double-booking."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
import pytest

from sovereign_hq.federation.carrier import CarrierDesk
from sovereign_hq.federation.deals import DealLedger, InvalidTransition
from sovereign_hq.federation.keys import agent_key
from sovereign_hq.federation.negotiation import (
    Bid,
    Decline,
    Probe,
    load_partner,
    quote,
    verify_bid,
)

PARTNERS = Path(__file__).resolve().parents[1] / "agents" / "partners"


def probe(**changes) -> Probe:
    fields = {
        "probe_id": "prb-test",
        "requester": "caravan-hq",
        "origin": "Antwerp BE",
        "destination": "Riyadh SA",
        "weight_kg": 310,
        "temperature_controlled": True,
        "deadline": datetime.now(UTC) + timedelta(days=21),
    }
    return Probe(**(fields | changes))


def test_the_bid_logic_prices_the_lane_and_declines_what_it_cannot_do():
    gulf = load_partner(PARTNERS, "gulf-reefer")
    now = datetime.now(UTC)
    bid = quote(gulf, probe(), now)
    assert isinstance(bid, Bid)
    assert bid.price_eur == 609.13  # (9400 km x 0.31 t x 0.12 + 180) x 1.15
    assert bid.eta == now + timedelta(hours=12 + 300)
    budget = quote(gulf, probe(max_price_eur=580.0), now)
    assert isinstance(budget, Bid) and budget.price_eur == 580.0  # still above the 5% floor
    cheap = quote(gulf, probe(max_price_eur=500.0), now)
    assert isinstance(cheap, Decline) and "lowest price is 556.16" in cheap.reason
    wrong_lane = quote(gulf, probe(destination="Oslo NO"), now)
    assert isinstance(wrong_lane, Decline) and "don't serve" in wrong_lane.reason


def test_signed_bids_reserve_capacity_until_they_expire(tmp_path):
    gulf = load_partner(PARTNERS, "gulf-reefer")
    key = agent_key(tmp_path, gulf.partner_id)
    desk = CarrierDesk(gulf, key)
    now = datetime.now(UTC)
    first = desk.handle(probe(probe_id="prb-1").model_dump(mode="json"), now)
    bid = verify_bid(first["token"], key.public_key(), gulf.public_url, "caravan-hq")
    with pytest.raises(jwt.InvalidAudienceError):
        verify_bid(first["token"], key.public_key(), gulf.public_url, "someone-else")
    assert desk.handle(probe(probe_id="prb-2").model_dump(mode="json"), now)["kind"] == "bid"
    third = desk.handle(probe(probe_id="prb-3").model_dump(mode="json"), now)
    assert third["kind"] == "decline" and "only 80 kg free" in third["reason"]
    later = now + timedelta(minutes=gulf.bid_ttl_minutes)
    assert desk.handle(probe(probe_id="prb-4").model_dump(mode="json"), later)["kind"] == "bid"
    ledger = DealLedger(tmp_path / "deals.json")
    ledger.record_offer(gulf.public_url, bid, first["token"])
    ledger.move(bid.bid_id, "declined")
    with pytest.raises(InvalidTransition):
        ledger.move(bid.bid_id, "accepted")
