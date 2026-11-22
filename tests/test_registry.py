"""Rollback automation: a bad release is swapped back to the last good one, then deploys freeze."""

from datetime import UTC, datetime, timedelta

import pytest

from sovereign_hq.healing.registry import (
    DeployFrozen,
    Registry,
    check_health,
    simulated_traffic,
)

NOW = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def test_bad_release_rolls_back_to_the_last_good_one_and_deploys_freeze(tmp_path):
    profile = tmp_path / "dispatcher.yaml"
    profile.write_text("name: dispatcher\n", encoding="utf-8")
    registry = Registry(tmp_path / "registry.json")
    first = registry.deploy("dispatcher", profile, "qwen3.5:4b", "logic", NOW)
    registry.mark_good()
    second = registry.deploy("dispatcher", profile, "qwen3.5:4b", "creative", NOW)
    assert first.config_hash != second.config_hash and registry.state.active == "v2"
    health = check_health(simulated_traffic("v2", healthy=False), 3000, 0.05)
    assert not health.healthy
    target = registry.rollback("v2 unhealthy", NOW, freeze_hours=2)
    assert target is not None and target.version == "v1"
    reloaded = Registry(tmp_path / "registry.json")  # the pointer survived on disk
    assert reloaded.state.active == "v1" and reloaded.release("v2").status == "bad"
    with pytest.raises(DeployFrozen):
        reloaded.deploy("dispatcher", profile, "qwen3.5:4b", "balanced", NOW)
    later = NOW + timedelta(hours=3)  # the freeze has run out
    assert reloaded.deploy("dispatcher", profile, "qwen3.5:4b", "balanced", later).version == "v3"
    assert not (tmp_path / "registry.tmp").exists()


def test_the_sentinel_needs_enough_calls_and_checks_p99_and_errors():
    calm = simulated_traffic("v1", healthy=True)
    assert check_health(calm, 3000, 0.05).healthy
    assert not check_health(calm[:5], 3000, 0.05).healthy  # too few calls to judge
    slow = [{"duration_ms": 900.0, "status": "UNSET"}] * 19 + [
        {"duration_ms": 9000.0, "status": "ERROR"}
    ]
    health = check_health(slow, 3000, 0.01)
    assert health.problems == ["p99 7461 ms is over 3000 ms", "errors 5% are over 1%"]
