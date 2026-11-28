"""Territorial residency: personal data, resources and keys stay inside one territory.

Three border controls, like a cloud's region rules for GDPR and DORA:
- a region lock that refuses to create anything outside the territory,
- an envelope check that refuses personal data from agents outside the territory,
- a key vault per region whose keys never travel (no multi-region replication).
And a border guard that uses the speed of light to check where a partner can really be.
"""

import base64
import json
import math
import os
from pathlib import Path
from typing import Literal

import yaml
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import BaseModel, ValidationInfo, field_validator

FIBRE_KM_PER_MS = 200.0  # light in glass fibre covers about 200 km every millisecond
EARTH_RADIUS_KM = 6371.0


class ResidencyViolation(Exception):
    """Something tried to cross the territory's border."""


class Region(BaseModel):
    city: str
    country: str
    territory: str
    lat: float
    lon: float


class ResidencyPolicy(BaseModel):
    territory: str
    home_region: str
    regions: dict[str, Region]

    def region(self, name: str) -> Region:
        if name not in self.regions:
            raise ResidencyViolation(f"unknown region {name!r}")
        return self.regions[name]

    def inside(self, name: str) -> bool:
        return self.region(name).territory == self.territory

    def region_lock(self, resource: str, region: str) -> None:
        """Like a cloud's service control policy: no resource is created outside the territory."""
        if not self.inside(region):
            where = self.region(region)
            raise ResidencyViolation(
                f"{resource} may not be created in {region} ({where.city}, {where.territory}): "
                f"outside the {self.territory} territory"
            )


def load_residency(path: Path) -> ResidencyPolicy:
    return ResidencyPolicy.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


class Envelope(BaseModel):
    """What an agent sends us. Checked against the policy passed in the validation context."""

    sender: str
    origin_region: str
    data_class: Literal["personal", "operational", "public"]
    body: dict

    @field_validator("origin_region")
    @classmethod
    def known_region(cls, value: str, info: ValidationInfo) -> str:
        policy: ResidencyPolicy = info.context["policy"]
        policy.region(value)  # raises for a region we don't know
        return value

    @field_validator("data_class")
    @classmethod
    def personal_stays_home(cls, value: str, info: ValidationInfo) -> str:
        policy: ResidencyPolicy = info.context["policy"]
        origin = info.data.get("origin_region")
        if value == "personal" and origin and not policy.inside(origin):
            raise ValueError(f"personal data from {origin} is outside the {policy.territory}")
        return value


def admit(policy: ResidencyPolicy, data: dict) -> Envelope:
    """The residency-aware middleware: validate first, process after."""
    return Envelope.model_validate(data, context={"policy": policy})


class RegionalKeyVault:
    """One key per region and purpose. A key is used only in its own region and never copied."""

    def __init__(self, folder: Path, region: str) -> None:
        self.folder = folder / region
        self.region = region

    def key(self, name: str) -> bytes:
        path = self.folder / f"{name}.key"
        if not path.exists():
            self.folder.mkdir(parents=True, exist_ok=True)
            path.write_bytes(AESGCM.generate_key(bit_length=256))
        return path.read_bytes()

    def seal(self, name: str, plaintext: str) -> dict:
        nonce = os.urandom(12)
        cipher = AESGCM(self.key(name)).encrypt(nonce, plaintext.encode(), self.region.encode())
        return {
            "region": self.region,
            "key": name,
            "nonce": base64.b64encode(nonce).decode(),
            "ciphertext": base64.b64encode(cipher).decode(),
        }

    def open(self, sealed: dict) -> str:
        if sealed["region"] != self.region:
            raise ResidencyViolation(
                f"data sealed in {sealed['region']} can only be opened in {sealed['region']}"
            )
        nonce = base64.b64decode(sealed["nonce"])
        cipher = base64.b64decode(sealed["ciphertext"])
        key = self.key(sealed["key"])
        return AESGCM(key).decrypt(nonce, cipher, self.region.encode()).decode()

    def replicate(self, name: str, to_region: str) -> None:
        """Multi-region replication is switched off: copying a key would be cryptographic egress."""
        raise ResidencyViolation(
            f"key {name} stays in {self.region}; replication to {to_region} is off"
        )


def save_sealed(path: Path, sealed: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sealed, indent=2), encoding="utf-8")


def distance_km(a: Region, b: Region) -> float:
    """Great-circle distance between two cities (the haversine formula)."""
    lat1, lon1, lat2, lon2 = map(math.radians, (a.lat, a.lon, b.lat, b.lon))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(
        (lon2 - lon1) / 2
    ) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))


def max_distance_km(rtt_ms: float) -> float:
    """A reply can't travel faster than light: half the round trip times fibre speed."""
    return rtt_ms / 2 * FIBRE_KM_PER_MS


class BorderVerdict(BaseModel):
    rtt_ms: float
    radius_km: float
    claimed_region: str
    claimed_km: float
    nearest_foreign_km: float
    verdict: Literal["impossible", "inside", "unproven"]


def border_check(policy: ResidencyPolicy, rtt_ms: float, claimed_region: str) -> BorderVerdict:
    """Where can a peer that answers this fast be? Compare with where it says it is."""
    home = policy.region(policy.home_region)
    claimed = distance_km(home, policy.region(claimed_region))
    abroad = [r for r in policy.regions.values() if r.territory != policy.territory]
    foreign = min(distance_km(home, region) for region in abroad)
    radius = max_distance_km(rtt_ms)
    if claimed > radius:
        verdict = "impossible"  # it answered too fast to be that far away
    elif radius < foreign:
        verdict = "inside"  # too close to home to be in any foreign region we know
    else:
        verdict = "unproven"
    return BorderVerdict(
        rtt_ms=rtt_ms,
        radius_km=round(radius, 1),
        claimed_region=claimed_region,
        claimed_km=round(claimed, 1),
        nearest_foreign_km=round(foreign, 1),
        verdict=verdict,
    )
