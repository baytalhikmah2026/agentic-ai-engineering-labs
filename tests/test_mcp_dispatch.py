"""The dispatch MCP server's quote tool: correct prices, and bad input refused before it runs."""

import asyncio

from mcp import Client

from sovereign_hq.mcp_servers import load_server


def call(settings, arguments: dict):
    async def scenario():
        async with Client(load_server("dispatch", settings)) as client:
            return await client.call_tool("quote_shipment", arguments)

    return asyncio.run(scenario())


def test_quote_adds_express_and_insurance(settings):
    result = call(
        settings,
        {"shipment_id": "SHP-1004", "carrier_id": "CAR-01", "express": True,
         "declared_value_eur": 50000},
    )
    assert not result.is_error
    quote = result.structured_content
    parts = (quote["base_eur"], quote["express_eur"], quote["insurance_eur"])
    assert parts == (1092.0, 273.0, 150.0)
    assert quote["total_eur"] == 1515.0
    assert quote["already_booked_with"] is None


def test_bad_input_and_unsafe_carrier_are_refused(settings):
    wrong_id = call(settings, {"shipment_id": "1004", "carrier_id": "CAR-01"})
    assert wrong_id.is_error
    assert "shipment_id" in wrong_id.content[0].text
    too_valuable = call(
        settings, {"shipment_id": "SHP-1004", "carrier_id": "CAR-01", "declared_value_eur": -5}
    )
    assert too_valuable.is_error
    warm_truck = call(settings, {"shipment_id": "SHP-1003", "carrier_id": "CAR-01"})
    assert warm_truck.is_error
    assert "needs cooled transport" in warm_truck.content[0].text
