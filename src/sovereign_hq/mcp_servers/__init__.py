"""Sovereign HQ's MCP servers: each one plugs part of the headquarters into any MCP host."""

from importlib import import_module

from mcp.server import MCPServer

from sovereign_hq.core.settings import Settings

# Where hosts can learn more about our servers (sent in the handshake).
PROJECT_URL = "https://github.com/baytalhikmah2026/agentic-ai-engineering-labs"

# Server name -> "module" (with a build_server function) or "module:function".
SERVERS: dict[str, str] = {
    "status": "sovereign_hq.mcp_servers.status",
    "records": "sovereign_hq.mcp_servers.records",
    "dispatch": "sovereign_hq.mcp_servers.dispatch",
    "carriers": "sovereign_hq.mcp_servers.catalog:build_carriers",
    "shipments": "sovereign_hq.mcp_servers.catalog:build_shipments",
    "customs": "sovereign_hq.mcp_servers.catalog:build_customs",
    "fx": "sovereign_hq.mcp_servers.catalog:build_fx",
    "docs": "sovereign_hq.mcp_servers.catalog:build_docs",
    "people": "sovereign_hq.mcp_servers.catalog:build_people",
    "board": "sovereign_hq.mcp_servers.catalog:build_board",
    "archive": "sovereign_hq.mcp_servers.catalog:build_archive",
    "k8s": "sovereign_hq.mcp_servers.k8s",
}


def load_server(name: str, settings: Settings) -> MCPServer:
    """Build one MCP server by its name, for example "status"."""
    if name not in SERVERS:
        known = ", ".join(sorted(SERVERS))
        raise KeyError(f"No MCP server called {name!r}. Known servers: {known}.")
    module, _, function = SERVERS[name].partition(":")
    return getattr(import_module(module), function or "build_server")(settings)
