"""Core memory: size limits, changes, and the agent seeing a new fact at once."""

from helpers import step

from sovereign_hq.memory.core import CoreMemory


def test_full_block_refuses_new_fact(settings):
    core = CoreMemory(settings.state_db, "anna")
    assert core.append("preferences", "x" * 300).startswith("Saved")
    assert core.append("preferences", "y" * 300).startswith("Error: block preferences is full")
    assert "y" not in core.read()["preferences"]


def test_replace_changes_and_reports_missing_text(settings):
    core = CoreMemory(settings.state_db, "anna")
    core.append("customer", "Works for Nordwind Pharma.")
    assert core.replace("customer", "Nordwind Pharma", "Crescent Labs").startswith("Saved")
    assert core.read()["customer"] == "- Works for Crescent Labs."
    assert core.replace("customer", "Atlantis", "x").startswith("Error")


def test_agent_sees_new_fact_in_its_next_prompt(make_agent):
    agent = make_agent(
        "dispatcher",
        [
            step("Save.", "core_memory_append", block="preferences", fact="Prefers sea freight."),
            step("Done.", final="Noted: you prefer sea freight."),
        ],
        user="anna",
    )
    agent.run("Please remember that I prefer sea freight.")
    first_prompt = agent.llm.calls[0][0]["content"]
    second_prompt = agent.llm.calls[1][0]["content"]
    assert "Prefers sea freight." not in first_prompt
    assert "Prefers sea freight." in second_prompt
