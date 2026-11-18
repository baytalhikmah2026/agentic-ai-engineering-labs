"""Our own small MCP host: fetch prompts, and connect to our servers like any other host."""

import asyncio
import os
import sys
from dataclasses import dataclass
from pathlib import Path

import httpx2
from mcp import Client, StdioServerParameters
from mcp.client.streamable_http import streamable_http_client
from mcp.server import MCPServer
from mcp.types import ElicitRequestParams, ElicitResult
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, FloatPrompt, IntPrompt, Prompt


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


def stdio_params(name: str) -> StdioServerParameters:
    """How to start one of our servers as a separate program that talks over stdio."""
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "sovereign_hq", "mcp", "serve", name],
        env=dict(os.environ),
        cwd=Path.cwd(),
    )


@dataclass(frozen=True)
class Handshake:
    """What a host learns in the first moments of a connection."""

    mode: str
    protocol_version: str
    server_name: str
    server_title: str
    server_version: str
    capabilities: list[str]
    instructions: str


def handshake(name: str, mode: str = "auto") -> Handshake:
    """Connect to one of our servers over stdio and report what was negotiated."""

    async def connect() -> Handshake:
        async with Client(stdio_params(name), mode=mode) as client:
            info = client.server_info
            offered = client.server_capabilities.model_dump(exclude_none=True)
            return Handshake(
                mode=mode,
                protocol_version=client.protocol_version,
                server_name=info.name if info else "(not sent)",
                server_title=(info.title or "") if info else "",
                server_version=info.version if info else "",
                capabilities=sorted(offered),
                instructions=client.instructions or "",
            )

    return asyncio.run(connect())


@dataclass(frozen=True)
class Remote:
    """What a host sees after connecting to a server over the network."""

    protocol_version: str
    server_name: str
    tools: list[str]


def connect_remote(url: str, token: str) -> Remote:
    """Connect over Streamable HTTP with a bearer token and list the server's tools."""

    async def connect() -> Remote:
        headers = {"Authorization": f"Bearer {token}"}
        timeout = httpx2.Timeout(30.0, read=300.0)
        async with httpx2.AsyncClient(headers=headers, timeout=timeout) as http:
            async with Client(streamable_http_client(url, http_client=http)) as client:
                listed = await client.list_tools()
                info = client.server_info
                return Remote(
                    protocol_version=client.protocol_version,
                    server_name=info.name if info else "(not sent)",
                    tools=[tool.name for tool in listed.tools],
                )

    return asyncio.run(connect())


async def ask_in_terminal(context: object, params: ElicitRequestParams) -> ElicitResult:
    """Elicitation callback: show the server's question and fill in its form in the terminal."""
    console = Console()
    schema = getattr(params, "requested_schema", None)
    if schema is None:  # a URL request (open a web page) is not supported here
        return ElicitResult(action="decline")
    console.print(Panel(params.message, title="The server asks", border_style="magenta"))
    answers: dict[str, str | int | float | bool] = {}
    for name, field in schema.get("properties", {}).items():
        label = f"{name} ({field.get('description', '')})"
        kind = field.get("type")
        if kind == "boolean":
            answers[name] = Confirm.ask(label)
        elif kind == "integer":
            answers[name] = IntPrompt.ask(label)
        elif kind == "number":
            answers[name] = FloatPrompt.ask(label)
        else:
            answers[name] = Prompt.ask(label)
    if not Confirm.ask("Send these answers to the server?"):
        return ElicitResult(action="decline")
    return ElicitResult(action="accept", content=answers)

