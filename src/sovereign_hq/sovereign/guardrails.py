"""Infrastructure guardrails: hard limits, a deterministic auditor, a signed log, cease and desist.

The auditor is plain logic, no model: it adds up what the agents did and compares it with the
board's compliance manifest. Every finding goes into an append-only log where each entry is
chained to the one before and signed (the Lab 83 signatures), so nobody can quietly edit
history. A red line stops the whole headquarters until a person lifts the order.
"""

import hashlib
import json
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import BaseModel

from sovereign_hq.federation.contract import (
    Signature,
    canonical_json,
    sign_fingerprint,
    signature_valid,
)
from sovereign_hq.federation.keys import public_jwk
from sovereign_hq.sovereign.egress import KillSwitch


class Event(BaseModel):
    at: str  # "2026-11-29T14:10"
    kind: Literal["tokens", "api_call", "spend", "compressor_switch", "temperature", "redline"]
    mission: str = ""
    amount: int = 0  # tokens, or cents
    count: int = 1
    value: float | None = None  # °C
    detail: str = ""


class Manifest(BaseModel):
    limits: dict
    redlines: list[str]


class Violation(BaseModel):
    rule: str
    detail: str
    redline: bool = False


def load_manifest(path: Path) -> Manifest:
    return Manifest.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def load_events(path: Path) -> list[Event]:
    return [Event.model_validate(item) for item in yaml.safe_load(path.read_text("utf-8"))]


def audit(events: list[Event], manifest: Manifest) -> list[Violation]:
    """Compare what happened with the hard limits. Same events in, same findings out."""
    limits, found = manifest.limits, []
    tokens, calls, spend, switches = (defaultdict(int) for _ in range(4))
    for event in events:
        hour, day = event.at[:13], event.at[:10]
        if event.kind == "tokens":
            tokens[event.mission] += event.amount
        elif event.kind == "api_call":
            calls[hour] += event.count
        elif event.kind == "spend":
            spend[day] += event.amount
        elif event.kind == "compressor_switch":
            switches[hour] += event.count
        elif event.kind == "temperature":
            band = limits["temperature_c"]
            if not band["min"] <= event.value <= band["max"]:
                detail = f"{event.detail} at {event.value} °C ({event.at})"
                found.append(Violation(rule="temperature_c", detail=detail))
        elif event.kind == "redline":
            known = event.detail in manifest.redlines
            detail = f"{event.detail} ({event.at})"
            found.append(Violation(rule="redline", detail=detail, redline=known))
    checks = [
        ("tokens_per_mission", tokens, "mission"),
        ("api_calls_per_hour", calls, "hour"),
        ("spend_cents_per_day", spend, "day"),
        ("compressor_switches_per_hour", switches, "hour"),
    ]
    for rule, totals, unit in checks:
        for key, total in totals.items():
            if total > limits[rule]:
                detail = f"{total} in {unit} {key} (limit {limits[rule]})"
                found.append(Violation(rule=rule, detail=detail))
    return found


class AuditLog:
    """Append-only: each entry carries the hash of the previous one and its own signature."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def entries(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text("utf-8").splitlines()]

    def append(self, rule: str, detail: str, action: str, key: Ed25519PrivateKey) -> dict:
        previous = self.entries()
        body = {
            "seq": len(previous) + 1,
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "rule": rule,
            "detail": detail,
            "action": action,
            "prev": previous[-1]["hash"] if previous else "0" * 64,
        }
        digest = hashlib.sha256(canonical_json(body)).hexdigest()
        signature = sign_fingerprint(digest, key, "guardrail-auditor")
        entry = {**body, "hash": digest, "signature": signature.model_dump()}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def verify(self, public: Ed25519PublicKey) -> list[str]:
        """Recompute every hash, link and signature. An empty list means untouched history."""
        problems, previous, jwk = [], "0" * 64, public_jwk(public)
        for entry in self.entries():
            body = {k: v for k, v in entry.items() if k not in ("hash", "signature")}
            digest = hashlib.sha256(canonical_json(body)).hexdigest()
            if digest != entry["hash"]:
                problems.append(f"entry {entry['seq']}: changed after it was written")
            if entry["prev"] != previous:
                problems.append(f"entry {entry['seq']}: the chain is broken before it")
            if not signature_valid(entry["hash"], Signature(**entry["signature"]), jwk):
                problems.append(f"entry {entry['seq']}: signature does not match")
            previous = entry["hash"]
        return problems


class CeaseOrder:
    """Cease and desist: a red line was crossed. All traffic stops until a person lifts it."""

    def __init__(self, path: Path, switch: KillSwitch) -> None:
        self.path, self.switch = path, switch

    def active(self) -> dict | None:
        if not self.path.exists():
            return None
        return json.loads(self.path.read_text("utf-8"))

    def issue(self, reason: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        order = {"issued_at": datetime.now(UTC).isoformat(timespec="seconds"), "reason": reason}
        self.path.write_text(json.dumps(order, indent=2), encoding="utf-8")
        self.switch.engage(f"cease and desist: {reason}")

    def lift(self) -> bool:
        if not self.path.exists():
            return False
        self.path.unlink()
        self.switch.release()
        return True
