"""The status MCP server, called in-process through a real MCP client."""

import asyncio

from mcp import Client

from sovereign_hq.mcp_servers import load_server


def test_status_server_lists_its_tool(settings):
    async def scenario() -> list[str]:
        async with Client(load_server("status", settings)) as client:
            listed = await client.list_tools()
            return [tool.name for tool in listed.tools]

    assert asyncio.run(scenario()) == ["hq_status"]


def test_hq_status_reports_the_seed_data(settings):
    async def scenario() -> dict:
        async with Client(load_server("status", settings)) as client:
            result = await client.call_tool("hq_status", {})
            assert not result.is_error
            return result.structured_content

    status = asyncio.run(scenario())
    assert (status["shipments"], status["carriers"], status["bookings"]) == (12, 6, 0)
    assert status["awaiting_carrier"] == ["SHP-1003", "SHP-1004", "SHP-1010"]
