"""Rollback automation: a versioned registry of agent releases, health sentinels and a freeze.

A release is one exact configuration of an agent: its personnel file, chat model and sampling
preset, fingerprinted with a hash. The registry has one pointer, `active`. After a deploy,
sentinels watch latency (p99) and errors; a bad release is rolled back to the last good one by
swapping the pointer in one atomic file write, and deploys are frozen until a person looks.
"""

import hashlib
import json
import os
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel


class DeployFrozen(RuntimeError):
    """Deploys are frozen after a rollback, until a person lifts the freeze."""


class Release(BaseModel):
    version: str
    profile: str
    model: str
    sampling: str
    config_hash: str
    created_at: datetime
    status: str = "new"  # new -> good | bad


class Freeze(BaseModel):
    until: datetime
    reason: str


class RegistryState(BaseModel):
    active: str | None = None
    releases: list[Release] = []
    freeze: Freeze | None = None


@dataclass(frozen=True)
class Health:
    calls: int
    p99_ms: float
    error_rate: float
    problems: list[str] = field(default_factory=list)

    @property
    def healthy(self) -> bool:
        return not self.problems


def config_hash(profile_path: Path, model: str, sampling: str) -> str:
    """One fingerprint for the exact configuration: same files and settings, same hash."""
    digest = hashlib.sha256(profile_path.read_bytes())
    digest.update(f"|{model}|{sampling}".encode())
    return digest.hexdigest()[:16]


class Registry:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.state = RegistryState()
        if path.exists():
            self.state = RegistryState.model_validate_json(path.read_text(encoding="utf-8"))

    def save(self) -> None:
        """Write a temporary file, then swap it in: readers see the old or the new, never half."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(self.state.model_dump_json(indent=2), encoding="utf-8")
        os.replace(temporary, self.path)

    def release(self, version: str | None) -> Release | None:
        return next((item for item in self.state.releases if item.version == version), None)

    @property
    def active(self) -> Release | None:
        return self.release(self.state.active)

    def last_good(self, before: str) -> Release | None:
        """The newest release marked good that is older than `before`."""
        good = [item for item in self.state.releases if item.status == "good"]
        older = [item for item in good if int(item.version[1:]) < int(before[1:])]
        return older[-1] if older else None

    def frozen(self, now: datetime) -> Freeze | None:
        freeze = self.state.freeze
        return freeze if freeze and now < freeze.until else None

    def deploy(
        self, profile: str, profile_path: Path, model: str, sampling: str, now: datetime
    ) -> Release:
        freeze = self.frozen(now)
        if freeze:
            raise DeployFrozen(f"frozen until {freeze.until:%Y-%m-%d %H:%M}: {freeze.reason}")
        release = Release(
            version=f"v{len(self.state.releases) + 1}",
            profile=profile,
            model=model,
            sampling=sampling,
            config_hash=config_hash(profile_path, model, sampling),
            created_at=now,
        )
        self.state.releases.append(release)
        self.state.active = release.version
        self.save()
        return release

    def mark_good(self) -> None:
        if self.active:
            self.active.status = "good"
            self.save()

    def rollback(self, reason: str, now: datetime, freeze_hours: float) -> Release | None:
        """Point back to the last good release, mark the bad one, freeze deploys."""
        bad = self.active
        if bad is None:
            return None
        bad.status = "bad"
        target = self.last_good(bad.version)
        if target is not None:
            self.state.active = target.version  # the one atomic pointer swap
        self.state.freeze = Freeze(until=now + timedelta(hours=freeze_hours), reason=reason)
        self.save()
        return target

    def unfreeze(self) -> None:
        self.state.freeze = None
        self.save()


def check_health(
    spans: list[dict[str, Any]],
    p99_limit_ms: float,
    error_limit: float,
    min_calls: int = 10,
) -> Health:
    """The sentinel: enough calls, p99 latency under the limit, error share under the limit."""
    if len(spans) < min_calls:
        return Health(len(spans), 0.0, 0.0, [f"only {len(spans)} calls, need {min_calls}"])
    p99 = float(np.percentile([span["duration_ms"] for span in spans], 99))
    errors = sum(1 for span in spans if span["status"] == "ERROR") / len(spans)
    problems = []
    if p99 > p99_limit_ms:
        problems.append(f"p99 {p99:.0f} ms is over {p99_limit_ms:.0f} ms")
    if errors > error_limit:
        problems.append(f"errors {errors:.0%} are over {error_limit:.0%}")
    return Health(len(spans), p99, errors, problems)


def spans_since(folder: Path, since: datetime) -> list[dict[str, Any]]:
    """Model and tool spans from every local trace file that started after `since`."""
    since_ns = since.timestamp() * 1_000_000_000
    spans = []
    for path in folder.glob("*.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                span = json.loads(line)
                if span["start"] >= since_ns and span["name"].startswith(("llm.", "tool.")):
                    spans.append(span)
    return spans


def simulated_traffic(version: str, healthy: bool, calls: int = 40) -> list[dict[str, Any]]:
    """Practice traffic after a deploy: calm for a good release, slow and failing for a bad one."""
    rng = random.Random(f"{version}-{healthy}")
    spans = []
    for _ in range(calls):
        if healthy:
            duration, failed = max(200.0, rng.gauss(800, 150)), False
        else:
            duration, failed = max(200.0, rng.gauss(2600, 900)), rng.random() < 0.2
        status = "ERROR" if failed else "UNSET"
        spans.append({"name": "llm.chat", "duration_ms": round(duration, 1), "status": status})
    return spans
