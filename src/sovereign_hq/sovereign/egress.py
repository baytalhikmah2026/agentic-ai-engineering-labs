"""Zero data egress: agents may only reach hosts on an allow-list, and every attempt is logged.

Egress means data leaving the building. The network layers (an internal Docker network, a
Kubernetes NetworkPolicy) stop traffic below our code; this guard stops it inside our code, as
the request is about to leave, and writes down who tried to reach where. If the sovereignty
auditor ever sees a packet escape, it pulls the kill switch and every outgoing call stops.
"""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx
import yaml
from pydantic import BaseModel

OUTSIDE_WORLD = ["http://example.com/", "https://pypi.org/simple/"]


class EgressBlocked(httpx.TransportError):
    """A request to a host that isn't on the allow-list, or any request while the switch is on."""


class EgressPolicy(BaseModel):
    allowed_hosts: list[str]  # exact names, or "*.example.org" for a whole domain

    def allows(self, url: str) -> bool:
        host = httpx.URL(url).host
        for allowed in self.allowed_hosts:
            if allowed.startswith("*.") and host.endswith(allowed[1:]):
                return True
            if host == allowed:
                return True
        return False


def load_policy(path: Path) -> EgressPolicy:
    return EgressPolicy.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


class EgressLog:
    """One JSON line per attempt: when, where to, and whether it was allowed."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def record(self, url: str, allowed: bool) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "host": httpx.URL(url).host,
            "url": url,
            "allowed": allowed,
        }
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(entry) + "\n")

    def entries(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines()]


class KillSwitch:
    """A file that says "stop all outgoing traffic". It stays on until a person releases it."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def engaged(self) -> dict | None:
        if not self.path.exists():
            return None
        return json.loads(self.path.read_text(encoding="utf-8"))

    def engage(self, reason: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        state = {"engaged_at": datetime.now(UTC).isoformat(timespec="seconds"), "reason": reason}
        self.path.write_text(json.dumps(state, indent=2), encoding="utf-8")

    def release(self) -> bool:
        if not self.path.exists():
            return False
        self.path.unlink()
        return True


class GuardedTransport(httpx.AsyncBaseTransport):
    """Checks every request against the policy before it reaches the real transport."""

    def __init__(
        self,
        policy: EgressPolicy,
        log: EgressLog,
        inner: httpx.AsyncBaseTransport,
        kill_switch: KillSwitch | None = None,
    ) -> None:
        self.policy = policy
        self.log = log
        self.inner = inner
        self.kill_switch = kill_switch

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if self.kill_switch and self.kill_switch.engaged():
            self.log.record(url, False)
            raise EgressBlocked("the egress kill switch is on: no traffic leaves", request=request)
        allowed = self.policy.allows(url)
        self.log.record(url, allowed)
        if not allowed:
            raise EgressBlocked(f"egress to {request.url.host} is not allowed", request=request)
        return await self.inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self.inner.aclose()


def reaches(url: str, timeout: float = 5.0) -> bool:
    """True if anything at all answers: one answer means a packet got out and came back."""
    try:
        httpx.get(url, timeout=timeout)
    except httpx.HTTPError:
        return False
    return True


def audit(
    switch: KillSwitch, urls: list[str], probe: Callable[[str], bool] = reaches
) -> dict[str, bool]:
    """The sovereignty auditor: try to reach the outside world; one escape pulls the switch."""
    results = {url: probe(url) for url in urls}
    escaped = [url for url, reached in results.items() if reached]
    if escaped:
        switch.engage(f"the auditor reached {', '.join(escaped)}")
    return results
