"""The broker on the network: an A2A 1.0 card and JSON-RPC endpoint around the BeeAI agent.

BeeAI's own A2A adapter targets an older A2A version, so we use the official a2a-sdk 1.3 here,
exactly like Caravan does. Any A2A client can now work with this agent, whatever it's built on.
"""

import os

import uvicorn
from a2a.helpers import new_text_message
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentProvider,
    AgentSkill,
    UnsupportedOperationError,
)
from starlette.applications import Starlette

from beeai_dispatcher.agent import agent_from_env

PORT = int(os.getenv("BROKER_PORT", "8304"))


def broker_card(base_url: str) -> AgentCard:
    skill = AgentSkill(
        id="plan-delegation",
        name="Plan and delegate a shipment",
        description="Turns a shipping request into legs, trusted carriers and customs papers.",
        tags=["logistics", "broker", "beeai"],
        examples=["Move 420 kg of insulin from Rotterdam NL to Dubai AE within 14 days"],
        input_modes=["text/plain"],
        output_modes=["text/plain"],
    )
    return AgentCard(
        name="Levant Freight Brokers Dispatcher",
        description="A BeeAI RequirementAgent that plans multi-leg shipments and finds carriers.",
        version="1.0.0",
        supported_interfaces=[
            AgentInterface(
                url=f"{base_url}/a2a", protocol_binding="JSONRPC", protocol_version="1.0"
            )
        ],
        provider=AgentProvider(organization="Levant Freight Brokers", url="https://levant.example"),
        capabilities=AgentCapabilities(streaming=False, push_notifications=False),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        skills=[skill],
    )


class BrokerDesk(AgentExecutor):
    """Every request gets a fresh RequirementAgent, so customers never share a memory."""

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        output = await agent_from_env().run(context.get_user_input(), max_iterations=12)
        reply = output.last_message.text
        await event_queue.enqueue_event(new_text_message(reply, context_id=context.context_id))

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise UnsupportedOperationError("Plans are answered at once; there is nothing to cancel.")


def build_app(base_url: str) -> Starlette:
    card = broker_card(base_url)
    handler = DefaultRequestHandler(
        agent_executor=BrokerDesk(), task_store=InMemoryTaskStore(), agent_card=card
    )
    routes = [*create_agent_card_routes(card), *create_jsonrpc_routes(handler, rpc_url="/a2a")]
    return Starlette(routes=routes)


def main() -> None:
    print(f"Levant Freight Brokers Dispatcher (BeeAI) at http://localhost:{PORT}")
    uvicorn.run(build_app(f"http://localhost:{PORT}"), host="127.0.0.1", port=PORT)
