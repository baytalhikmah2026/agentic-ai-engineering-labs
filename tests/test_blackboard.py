"""Blackboard rules that need no Redis: sections are private for writing."""

import pytest

from sovereign_hq.agent.profiles import load_profile
from sovereign_hq.memory.blackboard import Blackboard, PostArgs, build_blackboard_tools


def test_agent_cannot_write_in_another_section():
    board = Blackboard("redis://localhost:6379/0")
    with pytest.raises(PermissionError, match="may write only in customs"):
        board.write("dispatch", "SHP-1003", "Book CAR-03.", "customs_clerk", "customs")


def test_profiles_have_their_own_sections(settings):
    dispatcher = load_profile("dispatcher", settings.profiles_dir)
    clerk = load_profile("customs_clerk", settings.profiles_dir)
    assert (dispatcher.namespace, clerk.namespace) == ("dispatch", "customs")
    tools = build_blackboard_tools(Blackboard("redis://localhost:6379/0"), None)
    answer = tools["post_note"].func(PostArgs(key="SHP-1003", value="No section here."))
    assert answer == "Error: you have no section on the blackboard."
