"""Our own small MCP host: fetch a prompt from one of our servers as chat messages."""

import asyncio

from mcp import Client
from mcp.server import MCPServer


def parse_pairs(pairs: list[str]) -> dict[str, str]:
    """Turn ["shipment_id=SHP-1003", "tone=formal"] into a dictionary."""
    arguments = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not key:
            raise ValueError(f"Write arguments as key=value, not {pair!r}.")
        arguments[key.strip()] = value.strip()
    return arguments


def get_prompt_messages(
    server: MCPServer, name: str, arguments: dict[str, str]
) -> list[dict[str, str]]:
    """Ask the server for a prompt (prompts/get) and return it as role/content messages."""

    async def fetch() -> list[dict[str, str]]:
        async with Client(server) as client:
            result = await client.get_prompt(name, arguments)
        return [
            {"role": message.role, "content": message.content.text}
            for message in result.messages
        ]

    return asyncio.run(fetch())
