"""Prompt templates of the dispatch server: role, rules and facts in one fixed shape."""

import asyncio

import pytest
from mcp import Client, MCPError

from sovereign_hq.mcp_servers import load_server
from sovereign_hq.mcp_servers.host import get_prompt_messages, parse_pairs


def test_dispatch_offers_three_prompts(settings):
    async def scenario() -> list[str]:
        async with Client(load_server("dispatch", settings)) as client:
            listed = await client.list_prompts()
            return sorted(prompt.name for prompt in listed.prompts)

    assert asyncio.run(scenario()) == ["carrier_plan", "customer_update", "customs_checklist"]


def test_prompts_carry_the_role_and_the_facts(settings):
    server = load_server("dispatch", settings)
    plan = get_prompt_messages(server, "carrier_plan", parse_pairs(["shipment_id=shp-1003"]))
    assert plan[0]["role"] == "user"
    assert "You are Dana" in plan[0]["content"]
    assert '"shipment_id": "SHP-1003"' in plan[0]["content"]
    assert "CAR-01" not in plan[0]["content"]  # cold cargo: only cooled carriers are offered
    update = get_prompt_messages(server, "customer_update", {"shipment_id": "SHP-1003"})
    assert [message["role"] for message in update] == ["user", "assistant"]
    with pytest.raises(MCPError):
        get_prompt_messages(server, "customs_checklist", {"shipment_id": "SHP-9999"})
