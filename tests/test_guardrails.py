import json
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from sovereign_hq.sovereign.egress import KillSwitch
from sovereign_hq.sovereign.guardrails import (
    AuditLog,
    CeaseOrder,
    audit,
    load_events,
    load_manifest,
)

ROOT = Path(__file__).resolve().parents[1]


def test_the_auditor_finds_every_broken_limit_and_the_red_line():
    manifest = load_manifest(ROOT / "agents" / "compliance.yaml")
    findings = audit(load_events(ROOT / "data" / "seed" / "audit_day.yaml"), manifest)
    assert [f.rule for f in findings] == [
        "temperature_c",
        "redline",
        "tokens_per_mission",
        "api_calls_per_hour",
        "spend_cents_per_day",
        "compressor_switches_per_hour",
    ]
    assert [f.detail for f in findings if f.rule == "tokens_per_mission"] == [
        "72000 in mission M-0412 (limit 60000)"
    ]
    assert [f.redline for f in findings].count(True) == 1
    assert audit([], manifest) == []  # nothing happened, nothing to report


def test_the_signed_log_shows_tampering_and_cease_stops_all_traffic(tmp_path):
    key = Ed25519PrivateKey.generate()
    log = AuditLog(tmp_path / "audit.jsonl")
    log.append("spend_cents_per_day", "560000 in day 2026-11-29", "flagged for the board", key)
    log.append("redline", "unsigned_policy_loaded", "CEASE AND DESIST", key)
    assert log.verify(key.public_key()) == []
    lines = log.path.read_text("utf-8").splitlines()
    first = json.loads(lines[0])
    first["detail"] = "460000 in day 2026-11-29"  # someone makes the day look better
    log.path.write_text("\n".join([json.dumps(first), lines[1]]) + "\n", encoding="utf-8")
    assert log.verify(key.public_key()) == ["entry 1: changed after it was written"]
    switch = KillSwitch(tmp_path / "killswitch.json")
    order = CeaseOrder(tmp_path / "cease.json", switch)
    order.issue("unsigned_policy_loaded")
    assert order.active()["reason"] == "unsigned_policy_loaded" and switch.engaged()
    assert order.lift() and switch.engaged() is None and order.active() is None
