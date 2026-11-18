"""The bearer-token gate in front of MCP over HTTP: no token, no entry."""

import pytest
from starlette.testclient import TestClient

from sovereign_hq.mcp_servers import load_server
from sovereign_hq.mcp_servers.http import build_http_app

TOKEN = "t" * 40


def test_requests_without_the_right_token_are_refused(settings):
    app = build_http_app(load_server("status", settings), TOKEN, "127.0.0.1")
    client = TestClient(app)
    missing = client.post("/mcp", json={})
    wrong = client.post("/mcp", json={}, headers={"Authorization": "Bearer guess"})
    assert (missing.status_code, wrong.status_code) == (401, 401)
    assert missing.headers["www-authenticate"] == "Bearer"


def test_short_tokens_are_not_accepted(settings):
    with pytest.raises(ValueError, match="at least 32 characters"):
        build_http_app(load_server("status", settings), "secret", "127.0.0.1")
