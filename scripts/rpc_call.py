"""Send JSON-RPC 2.0 messages to the Sovereign HQ server and print request and response.

Run it from the project folder while `uv run sovereign-hq serve` is running, for example:
    uv run python scripts/rpc_call.py ping
    uv run python scripts/rpc_call.py shipment SHP-1003
    uv run python scripts/rpc_call.py ask "Which carriers could take SHP-1003?"
    uv run python scripts/rpc_call.py batch
    uv run python scripts/rpc_call.py broken
"""

import argparse
import json
from typing import Any

import httpx
from rich.console import Console

from sovereign_hq.core.settings import get_settings

console = Console()


def request(method: str, params: dict[str, Any] | None, request_id: int | None) -> dict[str, Any]:
    message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        message["params"] = params
    if request_id is not None:
        message["id"] = request_id
    return message


def send(body: str) -> None:
    settings = get_settings()
    url = f"http://{settings.api_host}:{settings.api_port}/rpc"
    console.rule("request")
    console.print(body)
    response = httpx.post(
        url, content=body, headers={"Content-Type": "application/json"}, timeout=300
    )
    console.rule(f"response (HTTP {response.status_code})")
    if response.content:
        console.print_json(response.text)
    else:
        console.print("(no body)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Send JSON-RPC 2.0 messages to Sovereign HQ.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("ping")
    shipment = sub.add_parser("shipment")
    shipment.add_argument("shipment_id")
    ask = sub.add_parser("ask")
    ask.add_argument("question")
    ask.add_argument("--profile", default="dispatcher")
    sub.add_parser("batch")
    sub.add_parser("broken")
    args = parser.parse_args()

    if args.command == "ping":
        body = json.dumps(request("system.ping", None, 1))
    elif args.command == "shipment":
        body = json.dumps(request("shipment.get", {"shipment_id": args.shipment_id}, 2))
    elif args.command == "ask":
        params = {"question": args.question, "profile": args.profile}
        body = json.dumps(request("agent.ask", params, 3))
    elif args.command == "batch":
        body = json.dumps(
            [
                request("shipment.get", {"shipment_id": "SHP-1001"}, 10),
                request("shipment.get", {"shipment_id": "SHP-9999"}, 11),
                request("shipment.get", {"shipment_id": "1003"}, 12),
                request("fleet.teleport", {}, 13),
                request("system.ping", None, None),
            ],
            indent=2,
        )
    else:
        body = '{"jsonrpc": "2.0", "method": "system.ping", "id": 1'
    send(body)


if __name__ == "__main__":
    main()
