"""Our own small MCP host: fetch prompts, and connect to our servers like any other host."""

import asyncio
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx2
from mcp import Client, StdioServerParameters
from mcp.client.streamable_http import streamable_http_client
from mcp.server import MCPServer
from mcp.types import (
    CreateMessageRequestParams,
    CreateMessageResult,
    ElicitRequestParams,
    ElicitResult,
    ErrorData,
    TextContent,
)
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, FloatPrompt, IntPrompt, Prompt

from sovereign_hq.llm.budget import BudgetExceeded
from sovereign_hq.llm.client import LLM

USER_REJECTED = -1  # the error code MCP uses when the user says no to a sampling request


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


def text_of(content: object) -> str:
    """The text of one sampling message, whether it holds one block or a list of blocks."""
    blocks = content if isinstance(content, list) else [content]
    return "\n".join(block.text for block in blocks if getattr(block, "type", "") == "text")


def make_sampling_callback(
    llm: LLM,
    max_calls: int = 3,
    max_tokens: int = 400,
    approve: Callable[[str], bool] | None = None,
):
    """A sampling callback with limits: a few calls per session, a token cap, a human yes."""
    calls = 0

    async def sample(context: object, params: CreateMessageRequestParams):
        nonlocal calls
        if calls >= max_calls:
            limit = f"Limit of {max_calls} model calls reached."
            return ErrorData(code=USER_REJECTED, message=limit)
        request = "\n\n".join(text_of(message.content) for message in params.messages)
        if approve is not None and not approve(request):
            return ErrorData(code=USER_REJECTED, message="The user declined the model call.")
        calls += 1
        messages = [{"role": "system", "content": params.system_prompt or ""}] + [
            {"role": message.role, "content": text_of(message.content)}
            for message in params.messages
        ]
        options = {"num_predict": min(params.max_tokens, max_tokens)}
        if params.temperature is not None:
            options["temperature"] = params.temperature
        try:
            reply = llm.chat(messages, options=options)
        except BudgetExceeded as error:
            return ErrorData(code=USER_REJECTED, message=str(error))
        return CreateMessageResult(
            role="assistant",
            content=TextContent(type="text", text=reply.text),
            model=llm.model,
            stop_reason="endTurn",
        )

    return sample


def approve_in_terminal(request: str) -> bool:
    """Show what a server wants the model to do, and ask the person first."""
    console = Console()
    console.print(Panel(request, title="A server wants to use your model", border_style="yellow"))
    return Confirm.ask("Allow this model call?")

