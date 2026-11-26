"""PROBE and BID: how Caravan asks partner carriers for a price, and how they answer.

A PROBE is a structured inquiry: lane, weight, cold chain or not, deadline, budget. A BID is the
carrier's offer: price, pickup, arrival, service level (on-time rate and late penalty) and a
time-to-live. Both travel as A2A data parts under our negotiation extension; the BID is signed
by the carrier (a JWT with EdDSA), so it can't be changed and stops being valid when it expires.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import jwt
import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import BaseModel, ConfigDict, Field

from sovereign_hq.core.ids import new_id
from sovereign_hq.federation.keys import key_id

NEGOTIATION_EXT = "https://caravan.example/a2a/ext/negotiation/v1"
REQUESTER = "caravan-hq"
LOADING_HOURS = 12  # the earliest pickup is the next loading slot


class Probe(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["probe"] = "probe"
    probe_id: str
    requester: str
    origin: str
    destination: str
    weight_kg: int = Field(gt=0)
    temperature_controlled: bool
    deadline: datetime
    max_price_eur: float | None = Field(default=None, gt=0)
    ready_at: datetime | None = None  # the goods can't be picked up before this


class Bid(BaseModel):
    kind: Literal["bid"] = "bid"
    bid_id: str
    probe_id: str
    provider: str
    requester: str
    origin: str
    destination: str
    weight_kg: int
    price_eur: float
    pickup_at: datetime
    eta: datetime
    expires_at: datetime
    on_time_pct: float
    penalty_eur_per_hour: float


class Decline(BaseModel):
    kind: Literal["decline"] = "decline"
    probe_id: str
    provider: str
    reason: str


class Lane(BaseModel):
    origin: str
    destination: str
    distance_km: float = Field(gt=0)
    hours: float = Field(gt=0)

    @property
    def tag(self) -> str:
        """How the lane appears in skill tags, for registries to search."""
        return f"lane:{self.origin}->{self.destination}"


class PartnerProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    partner_id: str
    name: str
    organization: str
    country: str = Field(min_length=2, max_length=2)
    website: str
    public_url: str
    temperature_controlled: bool
    lanes: list[Lane]
    rate_eur_per_tonne_km: float = Field(gt=0)
    handling_eur: float = Field(ge=0)
    capacity_kg: int = Field(gt=0)
    margin: float = Field(ge=0, le=1)
    min_margin: float = Field(ge=0, le=1)
    bid_ttl_minutes: int = Field(gt=0, le=1440)
    on_time_pct: float = Field(ge=0, le=100)
    penalty_eur_per_hour: float = Field(ge=0)

    def lane(self, origin: str, destination: str) -> Lane | None:
        for lane in self.lanes:
            if (lane.origin, lane.destination) == (origin, destination):
                return lane
        return None


def load_partner(folder: Path, partner_id: str) -> PartnerProfile:
    """Read agents/partners/<partner_id>.yaml."""
    data = yaml.safe_load((folder / f"{partner_id}.yaml").read_text(encoding="utf-8"))
    return PartnerProfile.model_validate(data)


def probe_for(
    shipment: dict[str, str], deadline_days: float, max_price_eur: float | None = None
) -> Probe:
    """A PROBE for one of our seed shipments; customer and cargo stay at home."""
    return Probe(
        probe_id=new_id("prb"),
        requester=REQUESTER,
        origin=shipment["origin"],
        destination=shipment["destination"],
        weight_kg=int(shipment["weight_kg"]),
        temperature_controlled=shipment["temperature_controlled"] == "true",
        deadline=datetime.now(UTC) + timedelta(days=deadline_days),
        max_price_eur=max_price_eur,
    )


def cost_eur(profile: PartnerProfile, lane: Lane, weight_kg: int) -> float:
    tonne_km = lane.distance_km * weight_kg / 1000
    return tonne_km * profile.rate_eur_per_tonne_km + profile.handling_eur


def quote(profile: PartnerProfile, probe: Probe, now: datetime) -> Bid | Decline:
    """The carrier's bid logic: can we do it, by when, and for how much?"""

    def decline(reason: str) -> Decline:
        return Decline(probe_id=probe.probe_id, provider=profile.partner_id, reason=reason)

    lane = profile.lane(probe.origin, probe.destination)
    if lane is None:
        return decline(f"we don't serve {probe.origin} -> {probe.destination}")
    if probe.temperature_controlled and not profile.temperature_controlled:
        return decline("we have no temperature-controlled equipment")
    pickup = now + timedelta(hours=LOADING_HOURS)
    if probe.ready_at is not None and probe.ready_at > pickup:
        pickup = probe.ready_at
    eta = pickup + timedelta(hours=lane.hours)
    if eta > probe.deadline:
        return decline(f"our earliest arrival {eta:%Y-%m-%d %H:%M} misses the deadline")
    cost = cost_eur(profile, lane, probe.weight_kg)
    price = round(cost * (1 + profile.margin), 2)
    if probe.max_price_eur is not None and price > probe.max_price_eur:
        lowest = round(cost * (1 + profile.min_margin), 2)
        if lowest > probe.max_price_eur:
            return decline(f"our lowest price is {lowest:.2f} EUR")
        price = probe.max_price_eur
    return Bid(
        bid_id=new_id("bid"),
        probe_id=probe.probe_id,
        provider=profile.partner_id,
        requester=probe.requester,
        origin=probe.origin,
        destination=probe.destination,
        weight_kg=probe.weight_kg,
        price_eur=price,
        pickup_at=pickup,
        eta=eta,
        expires_at=now + timedelta(minutes=profile.bid_ttl_minutes),
        on_time_pct=profile.on_time_pct,
        penalty_eur_per_hour=profile.penalty_eur_per_hour,
    )


def sign_bid(bid: Bid, key: Ed25519PrivateKey, issuer: str) -> str:
    """The BID as a signed JWT: issuer = the carrier's A2A address, audience = the requester,
    exp = the end of its time-to-live."""
    claims: dict[str, Any] = {
        **bid.model_dump(mode="json"),
        "iss": issuer.rstrip("/"),
        "aud": bid.requester,
        "exp": int(bid.expires_at.timestamp()),
    }
    return jwt.encode(claims, key, algorithm="EdDSA", headers={"kid": key_id(key.public_key())})


def verify_bid(token: str, key: Ed25519PublicKey, issuer: str, requester: str) -> Bid:
    """Check signature, issuer, audience and expiry; raise jwt.InvalidTokenError otherwise."""
    claims = jwt.decode(
        token, key, algorithms=["EdDSA"], audience=requester, issuer=issuer.rstrip("/")
    )
    return Bid.model_validate(claims)
