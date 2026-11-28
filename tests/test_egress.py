import asyncio

import httpx
import pytest

from sovereign_hq.sovereign.egress import (
    EgressBlocked,
    EgressLog,
    EgressPolicy,
    GuardedTransport,
    KillSwitch,
    audit,
)

POLICY = EgressPolicy(allowed_hosts=["localhost", "*.caravan.example"])


def answer_ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"ok": True})


async def fetch(transport: GuardedTransport, url: str) -> int:
    async with httpx.AsyncClient(transport=transport) as http:
        return (await http.get(url)).status_code


def test_only_allowed_hosts_get_out_and_every_attempt_is_logged(tmp_path):
    assert POLICY.allows("http://localhost:8301/a2a")
    assert POLICY.allows("https://registry.caravan.example/agents")
    assert not POLICY.allows("https://caravan.example.evil.org/")
    log = EgressLog(tmp_path / "egress.jsonl")
    guard = GuardedTransport(POLICY, log, httpx.MockTransport(answer_ok))
    assert asyncio.run(fetch(guard, "http://localhost:8301/")) == 200
    with pytest.raises(EgressBlocked, match="pypi.org"):
        asyncio.run(fetch(guard, "https://pypi.org/simple/"))
    assert [(e["host"], e["allowed"]) for e in log.entries()] == [
        ("localhost", True),
        ("pypi.org", False),
    ]


def test_an_escape_pulls_the_kill_switch_and_then_nothing_leaves(tmp_path):
    switch = KillSwitch(tmp_path / "killswitch.json")
    sealed = audit(switch, ["http://example.com/"], probe=lambda url: False)
    assert sealed == {"http://example.com/": False} and switch.engaged() is None
    audit(switch, ["http://example.com/"], probe=lambda url: True)
    assert "example.com" in switch.engaged()["reason"]
    log = EgressLog(tmp_path / "egress.jsonl")
    guard = GuardedTransport(POLICY, log, httpx.MockTransport(answer_ok), switch)
    with pytest.raises(EgressBlocked, match="kill switch"):
        asyncio.run(fetch(guard, "http://localhost:8301/"))  # even an allowed host
    assert switch.release()
    assert asyncio.run(fetch(guard, "http://localhost:8301/")) == 200
