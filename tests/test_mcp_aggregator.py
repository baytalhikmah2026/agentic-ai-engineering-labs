"""One client over several MCP servers: merged tool names and routed calls."""

import asyncio

from sovereign_hq.mcp_servers import load_server
from sovereign_hq.mcp_servers.aggregator import Aggregator, merge_tools


def test_colliding_tool_names_get_a_server_prefix():
    registry = merge_tools(
        {
            "carriers": [("lookup", "a carrier"), ("cooled_carriers", "cold ones")],
            "shipments": [("lookup", "a shipment")],
        }
    )
    assert sorted(registry) == ["carriers__lookup", "cooled_carriers", "shipments__lookup"]
    assert registry["shipments__lookup"].tool == "lookup"


def test_one_client_routes_calls_to_the_right_server(settings):
    async def scenario():
        servers = ["carriers", "shipments", "dispatch"]
        async with Aggregator(servers, lambda name: load_server(name, settings)) as hub:
            names = sorted(hub.registry)
            answer = await hub.call("shipments__lookup", {"shipment_id": "SHP-1003"})
        return names, answer

    names, (is_error, text) = asyncio.run(scenario())
    assert names == [
        "by_status",
        "carriers__lookup",
        "cooled_carriers",
        "quote_shipment",
        "shipments__lookup",
    ]
    assert not is_error
    assert "vaccines" in text
