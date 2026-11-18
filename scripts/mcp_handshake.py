"""The MCP handshake by hand: send `initialize` to one of our servers and print its answer.

Usage: uv run python scripts/mcp_handshake.py [server] [protocol version]
"""

import json
import subprocess
import sys

server = sys.argv[1] if len(sys.argv) > 1 else "dispatch"
asked_for = sys.argv[2] if len(sys.argv) > 2 else "2025-11-25"

process = subprocess.Popen(
    [sys.executable, "-m", "sovereign_hq", "mcp", "serve", server],
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    stderr=subprocess.DEVNULL,
    text=True,
    encoding="utf-8",
)


def send(message: dict) -> None:
    """One JSON-RPC message per line: that is the whole stdio framing."""
    line = json.dumps(message)
    print(f">>> {line}")
    process.stdin.write(line + "\n")
    process.stdin.flush()


def receive() -> dict:
    message = json.loads(process.stdout.readline())
    print(f"<<< {json.dumps(message)[:110]}...")
    return message


# 1. The client introduces itself and asks for a protocol version.
send(
    {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": asked_for,
            "capabilities": {},
            "clientInfo": {"name": "handshake-by-hand", "version": "1.0"},
        },
    }
)
result = receive()["result"]

# 2. The client confirms; from now on normal requests may flow.
send({"jsonrpc": "2.0", "method": "notifications/initialized"})
send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
tools = [tool["name"] for tool in receive()["result"]["tools"]]

process.stdin.close()
process.wait(timeout=10)

info = result["serverInfo"]
print()
print(f"Asked for protocol : {asked_for}")
print(f"Server agreed to   : {result['protocolVersion']}")
print(f"Server             : {info['name']} {info['version']} ({info.get('title', '')})")
print(f"Capabilities       : {', '.join(sorted(result['capabilities']))}")
print(f"Instructions       : {result.get('instructions', '')}")
print(f"Tools              : {', '.join(tools) or '(none)'}")
