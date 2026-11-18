"""The records MCP server: resources a host can read, and writes SQLite refuses."""

import asyncio
import json
import sqlite3

import pytest
from mcp import Client, MCPError

from sovereign_hq.core.db import open_db
from sovereign_hq.mcp_servers import load_server
from sovereign_hq.mcp_servers.records import connect_read_only


@pytest.fixture
def booked(settings):
    with open_db(settings.state_db) as db:
        db.execute(
            "INSERT INTO bookings VALUES (?, ?, ?)",
            ("SHP-1003", "CAR-03", "2026-11-18T09:00:00+00:00"),
        )
    return settings


def test_booking_resource_joins_shipment_and_carrier(booked):
    async def scenario() -> dict:
        async with Client(load_server("records", booked)) as client:
            listed = await client.list_resources()
            assert [str(item.uri) for item in listed.resources] == ["records://tables"]
            result = await client.read_resource("records://bookings/shp-1003")
            return json.loads(result.contents[0].text)

    booking = asyncio.run(scenario())
    assert booking["carrier_id"] == "CAR-03"
    assert booking["carrier"]["name"] == "ColdChain Air"
    assert booking["shipment"]["destination"] == "Riyadh SA"


def test_private_tables_and_writes_are_refused(booked):
    async def scenario() -> None:
        async with Client(load_server("records", booked)) as client:
            await client.read_resource("records://tables/messages")

    with pytest.raises(MCPError):
        asyncio.run(scenario())
    connection = connect_read_only(booked.state_db)
    with pytest.raises(sqlite3.OperationalError):
        connection.execute("DELETE FROM bookings")
    connection.close()
