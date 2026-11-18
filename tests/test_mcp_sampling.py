"""Sampling: the server borrows the client's model, and the client sets the limits."""

import asyncio

from helpers import FakeLLM
from mcp import Client
from mcp.types import CreateMessageRequestParams, CreateMessageResult, ErrorData, TextContent

from sovereign_hq.mcp_servers import load_server
from sovereign_hq.mcp_servers.host import make_sampling_callback


def test_summary_is_written_by_the_clients_model(settings):
    seen = []

    async def model(context, params) -> CreateMessageResult:
        seen.append(params)
        reply = "SHP-1006 is held at customs in Casablanca. We are on it."
        return CreateMessageResult(
            role="assistant", content=TextContent(type="text", text=reply), model="test-model"
        )

    async def scenario():
        server = load_server("dispatch", settings)
        async with Client(server, sampling_callback=model) as client:
            return await client.call_tool("summarize_for_customer", {"shipment_id": "SHP-1006"})

    result = asyncio.run(scenario())
    assert not result.is_error
    assert result.content[0].text.startswith("SHP-1006 summary (model: test-model):")
    assert seen[0].max_tokens == 200
    assert "customs_hold" in seen[0].messages[0].content.text


def test_client_limits_how_often_a_server_may_sample():
    llm = FakeLLM([{"text": "first"}, {"text": "second"}])
    sample = make_sampling_callback(llm, max_calls=1)  # type: ignore[arg-type]
    params = CreateMessageRequestParams(
        messages=[{"role": "user", "content": {"type": "text", "text": "Hi"}}], max_tokens=50
    )
    first = asyncio.run(sample(None, params))
    second = asyncio.run(sample(None, params))
    assert isinstance(first, CreateMessageResult)
    assert isinstance(second, ErrorData)
    assert "Limit of 1 model calls" in second.message
