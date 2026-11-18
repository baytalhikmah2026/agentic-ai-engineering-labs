"""Shared test fixtures: settings in a temporary folder and agents around a FakeLLM."""

from pathlib import Path
from typing import Any

import pytest
from helpers import FakeLLM

from sovereign_hq.agent.approvals import ApprovalStore
from sovereign_hq.agent.profiles import load_profile
from sovereign_hq.agent.react import ReActAgent
from sovereign_hq.agent.toolbox import build_toolbox
from sovereign_hq.core.settings import Settings
from sovereign_hq.memory.core import CoreMemory

PROJECT = Path(__file__).resolve().parents[1]


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        data_dir=PROJECT / "data",
        profiles_dir=PROJECT / "agents" / "profiles",
        state_db=tmp_path / "hq.sqlite",
        traces_dir=tmp_path / "traces",
    )


@pytest.fixture
def make_agent(settings: Settings):
    """Build a real agent around a FakeLLM with the given scripted replies."""

    def build(profile: str, replies: list[dict[str, Any]], user: str = "tester") -> ReActAgent:
        agent_profile = load_profile(profile, settings.profiles_dir)
        return ReActAgent(
            FakeLLM(replies),  # type: ignore[arg-type]
            build_toolbox(settings, user, agent_profile),
            agent_profile,
            max_steps=settings.max_steps,
            approvals=ApprovalStore(settings.state_db),
            memory=CoreMemory(settings.state_db, user).render,
        )

    return build
