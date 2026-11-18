"""Context efficiency: a shared prompt start, and history folded under a token budget."""

import re

from sovereign_hq.orchestration.prefix import CallStats, HistoryWindow, common_start, swarm_prompt

FACTS = {"shipment_id": "SHP-1003", "cargo": "vaccines", "destination": "Riyadh SA"}


def test_shared_first_layout_keeps_a_long_common_start():
    dana, omar = "Dana, dispatcher", "Omar, customs clerk"
    shared = common_start(
        swarm_prompt("shared-first", dana, FACTS), swarm_prompt("shared-first", omar, FACTS)
    )
    role_first = common_start(
        swarm_prompt("role-first", dana, FACTS), swarm_prompt("role-first", omar, FACTS)
    )
    assert shared > 250
    assert role_first == len("Your role: ")
    assert CallStats("shared-first", dana, 500, 50, 12.0).reused_pct == 90.0


def test_old_turns_are_folded_and_can_be_recalled():
    window = HistoryWindow(max_tokens=60)
    for turn in range(1, 9):
        window.add("user", f"Turn {turn}: SHP-1003 stays with CAR-04. Nothing else changed today.")
    assert [m["content"][:6] for m in window.messages[-4:]] == [
        "Turn 5", "Turn 6", "Turn 7", "Turn 8"
    ]
    fold = window.messages[0]["content"]
    ref = re.search(r"ref (\w+)", fold).group(1)
    assert window.recall(ref)[0]["content"].startswith("Turn 1:")
