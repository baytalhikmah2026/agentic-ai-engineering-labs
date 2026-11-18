"""Serve an MCP server over Streamable HTTP, behind a bearer-token check."""

import hmac
import json

import uvicorn
from mcp.server import MCPServer
from starlette.types import ASGIApp, Receive, Scope, Send

MCP_PATH = "/mcp"


class BearerTokenGate:
    """Let a request through only if it carries `Authorization: Bearer <token>`."""

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self.expected = f"Bearer {token}".encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":  # startup and shutdown messages pass untouched
            await self.app(scope, receive, send)
            return
        given = dict(scope["headers"]).get(b"authorization", b"")
        if hmac.compare_digest(given, self.expected):
            await self.app(scope, receive, send)
            return
        body = json.dumps({"error": "A valid bearer token is required."}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"www-authenticate", b"Bearer"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


def build_http_app(server: MCPServer, token: str, host: str) -> ASGIApp:
    """The server's Streamable HTTP app at /mcp, wrapped in the token gate."""
    if len(token) < 32:
        raise ValueError("SHQ_MCP_TOKEN must be set to a random value of at least 32 characters.")
    app = server.streamable_http_app(streamable_http_path=MCP_PATH, host=host)
    return BearerTokenGate(app, token)


def serve_http(server: MCPServer, token: str, host: str, port: int) -> None:
    """Run the server on http://<host>:<port>/mcp until Ctrl+C."""
    uvicorn.run(build_http_app(server, token, host), host=host, port=port, log_level="warning")
