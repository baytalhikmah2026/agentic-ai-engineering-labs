"""Multi-country trips: legs chained through customs, cheapest valid carrier, all or nothing."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sovereign_hq.core.seed import SeedData
from sovereign_hq.federation.carrier import CarrierDesk
from sovereign_hq.federation.keys import agent_key
from sovereign_hq.federation.negotiation import Decline, Probe, load_partner, verify_bid
from sovereign_hq.federation.trip import plan_trip

PROJECT = Path(__file__).resolve().parents[1]
STOPS = ["Rotterdam NL", "Istanbul TR", "Dubai AE"]


def federation(tmp_path, partner_ids: list[str], now: datetime):
    """In-memory carriers: find returns those serving the lane, ask answers like the real desk."""
    desks = {}
    for partner_id in partner_ids:
        profile = load_partner(PROJECT / "agents" / "partners", partner_id)
        desks[profile.public_url] = CarrierDesk(profile, agent_key(tmp_path, partner_id))

    async def find(skill: str, lane: str) -> list[str]:
        return [url for url, desk in desks.items() if desk.profile.lane(*lane.split("->"))]

    async def ask(url: str, probe: Probe):
        answer = desks[url].handle(probe.model_dump(mode="json"), now)
        if answer["kind"] == "decline":
            return Decline.model_validate(answer), ""
        key = desks[url].key.public_key()
        return verify_bid(answer["token"], key, url, probe.requester), answer["token"]

    return find, ask


def plan(tmp_path, partner_ids: list[str], days: float):
    rules = SeedData(PROJECT / "data").customs_rules
    now = datetime.now(UTC)
    find, ask = federation(tmp_path, partner_ids, now)
    deadline = now + timedelta(days=days)
    return now, asyncio.run(plan_trip(STOPS, 420, True, deadline, rules, now, find, ask))


def test_a_cold_chain_trip_chains_two_carriers_through_turkish_customs(tmp_path):
    now, trip = plan(tmp_path, ["delta-cold", "anatolia-express", "gulf-reefer"], days=14)
    first, second = trip.legs
    assert first.chosen and first.chosen[1].provider == "delta-cold"
    assert second.chosen and second.chosen[1].provider == "gulf-reefer"
    assert "anatolia-express: we have no temperature-controlled equipment" in first.refusals
    assert second.chosen[1].pickup_at == first.chosen[1].eta + timedelta(days=1)  # TR customs
    assert trip.total_eur == 825.09  # 368.86 + 456.23
    assert trip.delivered_at == now + timedelta(hours=12 + 70 + 24 + 110 + 48)
    assert trip.bookable and "certificate of origin" in trip.documents


def test_nothing_is_bookable_when_a_leg_has_no_carrier_or_the_deadline_is_missed(tmp_path):
    _, no_gulf = plan(tmp_path, ["delta-cold", "anatolia-express"], days=14)
    assert not no_gulf.bookable and no_gulf.problems == ["no carrier for Istanbul TR -> Dubai AE"]
    _, rushed = plan(tmp_path, ["delta-cold", "gulf-reefer"], days=10)
    assert not rushed.bookable and "after the deadline" in rushed.problems[0]
