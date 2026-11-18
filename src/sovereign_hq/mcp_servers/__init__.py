"""Sovereign HQ's MCP servers: each one plugs part of the headquarters into any MCP host."""

from importlib import import_module

from mcp.server import MCPServer

from sovereign_hq.core.settings import Settings

# Where hosts can learn more about our servers (sent in the handshake).
PROJECT_URL = "https://github.com/baytalhikmah2026/agentic-ai-engineering-labs"

# Server name -> module that has a build_server(settings) function.
SERVERS: dict[str, str] = {
    "status": "sovereign_hq.mcp_servers.status",
    "records": "sovereign_hq.mcp_servers.records",
    "dispatch": "sovereign_hq.mcp_servers.dispatch",
}


def load_server(name: str, settings: Settings) -> MCPServer:
    """Build one MCP server by its name, for example "status"."""
    if name not in SERVERS:
        known = ", ".join(sorted(SERVERS))
        raise KeyError(f"No MCP server called {name!r}. Known servers: {known}.")
    return import_module(SERVERS[name]).build_server(settings)
