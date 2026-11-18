"""One client, many servers: connect in parallel, merge the tool lists, route every call."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import anyio
from mcp import Client, MCPError

SEPARATOR = "__"  # colliding tools are renamed to <server>__<tool>


@dataclass(frozen=True)
class Route:
    """Where a tool in the merged list really lives."""

    server: str
    tool: str
    description: str


def merge_tools(tools_by_server: dict[str, list[tuple[str, str]]]) -> dict[str, Route]:
    """Unique tool names stay as they are; names offered by several servers get a prefix."""
    owners: dict[str, list[str]] = {}
    for server, tools in tools_by_server.items():
        for tool, _ in tools:
            owners.setdefault(tool, []).append(server)
    registry = {}
    for server, tools in sorted(tools_by_server.items()):
        for tool, description in tools:
            name = tool if len(owners[tool]) == 1 else f"{server}{SEPARATOR}{tool}"
            registry[name] = Route(server, tool, description)
    return registry


class Aggregator:
    """Holds one MCP connection per server, each in its own background task."""

    def __init__(
        self,
        names: list[str],
        connect_to: Callable[[str], Any],
        parallel: bool = True,
        **client_options: Any,
    ) -> None:
        self.names = names
        self.connect_to = connect_to  # server name -> what Client() accepts
        self.parallel = parallel
        self.client_options = client_options  # for example elicitation_callback=...
        self.clients: dict[str, Client] = {}
        self.failed: dict[str, str] = {}
        self.registry: dict[str, Route] = {}
        self.startup_seconds = 0.0

    async def _hold(self, name: str, ready: anyio.Event, closing: anyio.Event) -> None:
        """Open one connection, report it ready, keep it open until closing."""
        try:
            async with Client(self.connect_to(name), **self.client_options) as client:
                self.clients[name] = client
                ready.set()
                await closing.wait()
        except Exception as error:  # one broken server must not stop the others
            self.failed[name] = f"{type(error).__name__}: {error}"
        finally:
            ready.set()

    async def __aenter__(self) -> "Aggregator":
        self._closing = anyio.Event()
        self._group = anyio.create_task_group()
        await self._group.__aenter__()
        start = time.perf_counter()
        events = []
        for name in self.names:
            ready = anyio.Event()
            self._group.start_soon(self._hold, name, ready, self._closing)
            events.append(ready)
            if not self.parallel:  # cold start one by one, for comparison
                await ready.wait()
        for ready in events:
            await ready.wait()
        self.startup_seconds = time.perf_counter() - start
        await self.refresh()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        self._closing.set()
        await self._group.__aexit__(None, None, None)

    async def refresh(self) -> None:
        """Ask every connected server for its tools (all at once) and rebuild the registry."""
        found: dict[str, list[tuple[str, str]]] = {}

        async def list_one(name: str, client: Client) -> None:
            listed = await client.list_tools()
            found[name] = [(tool.name, tool.description or "") for tool in listed.tools]

        async with anyio.create_task_group() as group:
            for name, client in self.clients.items():
                group.start_soon(list_one, name, client)
        self.registry = merge_tools(found)

    async def call(self, name: str, arguments: dict[str, Any]) -> tuple[bool, str]:
        """Call a tool by its merged name; returns (is_error, text)."""
        route = self.registry.get(name)
        if route is None:
            return True, f"No tool called {name}. Use one of: {', '.join(sorted(self.registry))}."
        try:
            result = await self.clients[route.server].call_tool(route.tool, arguments)
        except MCPError as error:  # a refusal or protocol error: report it, don't crash
            return True, error.message
        text = "\n".join(part.text for part in result.content if part.type == "text")
        return bool(result.is_error), text
