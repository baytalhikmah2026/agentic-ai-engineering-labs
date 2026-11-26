"""A2A servers: the agent card, our public keys and the JSON-RPC endpoint in one FastAPI app."""

import re

from a2a.helpers import new_text_message
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import (
    add_a2a_routes_to_fastapi,
    create_agent_card_routes,
    create_jsonrpc_routes,
)
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import AgentCard, UnsupportedOperationError
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import FastAPI
from starlette.authentication import AuthenticationBackend
from starlette.middleware.authentication import AuthenticationMiddleware

from sovereign_hq.federation.card import A2A_PATH, JWKS_PATH
from sovereign_hq.federation.keys import jwks
from sovereign_hq.federation.oauth import unauthorized

SHIPMENT_ID = re.compile(r"SHP-\d{4}")


def build_app(
    card: AgentCard,
    executor: AgentExecutor,
    public: Ed25519PublicKey,
    auth: AuthenticationBackend | None = None,
) -> FastAPI:
    """Serve one agent: its card, its JWK Set and its A2A JSON-RPC endpoint (tokens optional)."""
    handler = DefaultRequestHandler(
        agent_executor=executor,
        task_store=InMemoryTaskStore(),
        agent_card=card,
        validate_input_modes=True,  # refuse formats the card doesn't list
    )
    app = FastAPI(title=card.name)
    add_a2a_routes_to_fastapi(
        app,
        agent_card_routes=create_agent_card_routes(card),
        jsonrpc_routes=create_jsonrpc_routes(handler, rpc_url=A2A_PATH),
    )
    published = jwks(public)
    app.add_api_route(JWKS_PATH, lambda: published, methods=["GET"])
    if auth is not None:
        app.add_middleware(AuthenticationMiddleware, backend=auth, on_error=unauthorized)
    return app


def track_reply(shipments: dict[str, dict[str, str]], text: str) -> str:
    """Status, route and ETA for every shipment ID in the text; never the customer's name."""
    found = SHIPMENT_ID.findall(text)
    if not found:
        return "I couldn't find a shipment number like SHP-1001 in your message."
    lines = []
    for shipment_id in found:
        row = shipments.get(shipment_id)
        if row is None:
            lines.append(f"{shipment_id}: not a Caravan shipment.")
            continue
        eta = row["eta"] or "not planned yet"
        lines.append(
            f"{shipment_id}: {row['status']} from {row['origin']} to {row['destination']}, "
            f"ETA {eta}."
        )
    return "\n".join(lines)


class TrackingDesk(AgentExecutor):
    """HQ's front desk for partner agents: answers tracking questions straight away."""

    def __init__(self, shipments: dict[str, dict[str, str]]) -> None:
        self.shipments = shipments

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        reply = track_reply(self.shipments, context.get_user_input())
        await event_queue.enqueue_event(new_text_message(reply, context_id=context.context_id))

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise UnsupportedOperationError("Tracking answers at once; there is nothing to cancel.")
