"""Elicitation: the booking tool pauses, asks the person, and acts on the answer."""

import asyncio

from mcp import Client
from mcp.types import ElicitResult

from sovereign_hq.core.db import open_db
from sovereign_hq.mcp_servers import load_server


def book_with_answer(settings, answer: ElicitResult, asked: list[str]):
    async def person(context, params) -> ElicitResult:
        asked.append(params.message)
        return answer

    async def scenario():
        server = load_server("dispatch", settings)
        async with Client(server, elicitation_callback=person) as client:
            return await client.call_tool("book_shipment", {"shipment_id": "SHP-1004"})

    return asyncio.run(scenario())


def test_booking_asks_and_books_the_chosen_carrier(settings):
    asked = []
    answer = ElicitResult(action="accept", content={"carrier_id": "CAR-05", "confirm": True})
    result = book_with_answer(settings, answer, asked)
    assert not result.is_error
    assert "Booked SHP-1004 with Anatolia Express (CAR-05)" in result.content[0].text
    assert "CAR-05 Anatolia Express: 1014.00 EUR" in asked[0]


def test_declining_books_nothing(settings):
    result = book_with_answer(settings, ElicitResult(action="decline"), [])
    assert result.content[0].text == "Nothing booked: the person chose to decline."
    with open_db(settings.state_db) as db:
        assert db.execute("SELECT COUNT(*) FROM bookings").fetchone()[0] == 0
