"""Deal state machines: no double-booking for the carrier, no lost offers for the requester.

The carrier's DealBook reserves capacity for every open BID until it expires, so it can never
promise the same reefer space twice. Caravan's DealLedger remembers every offer it received and
moves it through offered -> accepted, declined or expired, refusing any other step.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from sovereign_hq.federation.negotiation import Bid


class InvalidTransition(ValueError):
    """A deal was asked to move to a state it can't reach from where it is."""


class NoCapacity(RuntimeError):
    """The carrier has no free space left for this weight."""


def check_move(transitions: dict[str, set[str]], current: str, new: str) -> None:
    if new not in transitions.get(current, set()):
        raise InvalidTransition(f"can't go from {current} to {new}")


class Reservation(BaseModel):
    bid_id: str
    weight_kg: int
    expires_at: datetime
    state: str = "reserved"


class DealBook:
    """The carrier's side: capacity held for open bids."""

    TRANSITIONS = {"reserved": {"booked", "released"}}

    def __init__(self, capacity_kg: int) -> None:
        self.capacity_kg = capacity_kg
        self.reservations: dict[str, Reservation] = {}

    def release_expired(self, now: datetime) -> list[str]:
        released = []
        for item in self.reservations.values():
            if item.state == "reserved" and item.expires_at <= now:
                self.move(item.bid_id, "released")
                released.append(item.bid_id)
        return released

    def free_kg(self, now: datetime) -> int:
        self.release_expired(now)
        held = sum(
            item.weight_kg
            for item in self.reservations.values()
            if item.state in ("reserved", "booked")
        )
        return self.capacity_kg - held

    def reserve(self, bid: Bid, now: datetime) -> None:
        free = self.free_kg(now)
        if bid.weight_kg > free:
            raise NoCapacity(f"only {free} kg free until earlier offers expire")
        self.reservations[bid.bid_id] = Reservation(
            bid_id=bid.bid_id, weight_kg=bid.weight_kg, expires_at=bid.expires_at
        )

    def move(self, bid_id: str, state: str) -> None:
        item = self.reservations[bid_id]
        check_move(self.TRANSITIONS, item.state, state)
        item.state = state


class DealLedger:
    """Caravan's side: every offer received, saved in a JSON file."""

    TRANSITIONS = {"offered": {"accepted", "declined", "expired"}}

    def __init__(self, path: Path) -> None:
        self.path = path
        self.deals: dict[str, dict[str, Any]] = (
            json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        )

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.deals, indent=2), encoding="utf-8")

    def record_offer(self, partner_url: str, bid: Bid, token: str) -> None:
        self.deals[bid.bid_id] = {
            "partner_url": partner_url,
            "state": "offered",
            "bid": bid.model_dump(mode="json"),
            "token": token,
        }
        self.save()

    def bid(self, bid_id: str) -> Bid:
        return Bid.model_validate(self.deals[bid_id]["bid"])

    def refresh(self, now: datetime) -> None:
        """Offers whose time-to-live has passed become expired."""
        for bid_id, deal in self.deals.items():
            if deal["state"] == "offered" and self.bid(bid_id).expires_at <= now:
                deal["state"] = "expired"
        self.save()

    def move(self, bid_id: str, state: str) -> None:
        deal = self.deals[bid_id]
        check_move(self.TRANSITIONS, deal["state"], state)
        deal["state"] = state
        self.save()
