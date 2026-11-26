"""Multi-country trips: one PROBE per leg to every carrier the registries know, then book the chain.

A trip is a chain of legs through border hubs. Each leg can only start once the goods have
arrived and cleared customs at the hub, so every leg's PROBE carries a ready_at time. HQ asks all
carriers of a leg at the same time, picks the cheapest valid BID, and books nothing unless every
leg has a carrier and the goods arrive, customs included, before the deadline.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sovereign_hq.core.ids import new_id
from sovereign_hq.federation.negotiation import REQUESTER, Bid, Decline, Probe

Ask = Callable[[str, Probe], Awaitable[tuple[Bid | Decline, str]]]
Find = Callable[[str, str], Awaitable[list[str]]]


@dataclass
class Leg:
    origin: str
    destination: str
    ready_at: datetime
    offers: list[tuple[str, Bid, str]] = field(default_factory=list)  # (url, bid, token)
    refusals: list[str] = field(default_factory=list)
    chosen: tuple[str, Bid, str] | None = None


@dataclass
class TripPlan:
    legs: list[Leg]
    deadline: datetime
    delivered_at: datetime | None = None
    documents: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def total_eur(self) -> float:
        return round(sum(leg.chosen[1].price_eur for leg in self.legs if leg.chosen), 2)

    @property
    def bookable(self) -> bool:
        return not self.problems and all(leg.chosen for leg in self.legs)


def country(place: str) -> str:
    """'Istanbul TR' -> 'TR'."""
    return place.split()[-1]


def clearance(rules: dict[str, dict], place: str) -> timedelta:
    """Customs time when goods enter the country of this place."""
    return timedelta(days=rules.get(country(place), {}).get("clearance_days", 0))


def choose(offers: list[tuple[str, Bid, str]]) -> tuple[str, Bid, str] | None:
    """The cheapest BID; the earlier arrival wins a tie."""
    return min(offers, key=lambda offer: (offer[1].price_eur, offer[1].eta), default=None)


async def plan_trip(
    stops: list[str],
    weight_kg: int,
    temperature_controlled: bool,
    deadline: datetime,
    rules: dict[str, dict],
    now: datetime,
    find: Find,
    ask: Ask,
) -> TripPlan:
    """Plan a chain of legs between consecutive stops, one leg after another."""
    plan = TripPlan(legs=[], deadline=deadline)
    ready = now
    for origin, destination in zip(stops, stops[1:], strict=False):
        leg = Leg(origin, destination, ready)
        plan.legs.append(leg)
        probe = Probe(
            probe_id=new_id("prb"),
            requester=REQUESTER,
            origin=origin,
            destination=destination,
            weight_kg=weight_kg,
            temperature_controlled=temperature_controlled,
            deadline=deadline,
            ready_at=ready,
        )
        urls = await find("freight-quote", f"{origin}->{destination}")
        answers = await asyncio.gather(*(ask(url, probe) for url in urls), return_exceptions=True)
        for url, answer in zip(urls, answers, strict=True):
            if isinstance(answer, BaseException):
                leg.refusals.append(f"{url}: {answer}")
            elif isinstance(answer[0], Decline):
                leg.refusals.append(f"{answer[0].provider}: {answer[0].reason}")
            else:
                leg.offers.append((url, answer[0], answer[1]))
        leg.chosen = choose(leg.offers)
        if leg.chosen is None:
            plan.problems.append(f"no carrier for {origin} -> {destination}")
            return plan
        ready = leg.chosen[1].eta + clearance(rules, destination)
        for place in (origin, destination):
            for document in rules.get(country(place), {}).get("documents", []):
                if document not in plan.documents:
                    plan.documents.append(document)
    plan.delivered_at = ready
    if ready > deadline:
        plan.problems.append(f"delivered {ready:%Y-%m-%d %H:%M}, after the deadline")
    return plan
