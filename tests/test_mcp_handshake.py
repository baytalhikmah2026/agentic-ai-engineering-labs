"""What a host learns in the handshake: the agreed protocol version and who the server is."""

import asyncio

from mcp import Client

from sovereign_hq.mcp_servers import PROJECT_URL, load_server


def test_legacy_handshake_agrees_on_2025_11_25(settings):
    async def scenario():
        async with Client(load_server("dispatch", settings), mode="legacy") as client:
            return client.protocol_version, client.server_info

    version, info = asyncio.run(scenario())
    assert version == "2025-11-25"
    assert (info.name, info.title) == ("sovereign-hq-dispatch", "Sovereign HQ Dispatch Desk")
    assert info.website_url == PROJECT_URL


def test_every_server_introduces_itself(settings):
    for name in ("status", "records", "dispatch"):
        server = load_server(name, settings)
        assert server.name == f"sovereign-hq-{name}"
        assert server.instructions
