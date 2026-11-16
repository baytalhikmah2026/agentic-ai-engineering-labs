"""The HTTP door of Sovereign HQ: one JSON-RPC 2.0 endpoint at /rpc."""

from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from sovereign_hq import __version__
from sovereign_hq.agent.guards import AgentStopped, LoopDetected, StepLimitExceeded
from sovereign_hq.agent.profiles import load_profile
from sovereign_hq.agent.react import ReActAgent
from sovereign_hq.agent.tools import build_tools
from sovereign_hq.core.retry import RetryDepthExceeded
from sovereign_hq.core.seed import SeedData
from sovereign_hq.core.settings import Settings, get_settings
from sovereign_hq.llm.client import LLM
from sovereign_hq.protocol.jsonrpc import (
    AGENT_STOPPED,
    LOOP_DETECTED,
    NOT_FOUND,
    STEP_LIMIT,
    Dispatcher,
    RpcError,
)

STOP_CODES = {StepLimitExceeded: STEP_LIMIT, LoopDetected: LOOP_DETECTED}


class NoParams(BaseModel):
    pass


class ShipmentParams(BaseModel):
    shipment_id: str = Field(pattern=r"^SHP-\d{4}$")


class AskParams(BaseModel):
    question: str = Field(min_length=3)
    profile: str = "dispatcher"


def build_dispatcher(settings: Settings) -> Dispatcher:
    """Register every JSON-RPC method Sovereign HQ offers."""
    seed = SeedData(settings.data_dir)
    tools = build_tools(seed)
    dispatcher = Dispatcher()

    def ping(_: NoParams) -> dict[str, Any]:
        return {"pong": True, "version": __version__}

    def shipment_get(params: ShipmentParams) -> dict[str, str]:
        row = seed.shipments.get(params.shipment_id)
        if row is None:
            raise RpcError(NOT_FOUND, "Shipment not found", {"shipment_id": params.shipment_id})
        return row

    def agent_ask(params: AskParams) -> dict[str, Any]:
        try:
            profile = load_profile(params.profile, settings.profiles_dir)
        except FileNotFoundError:
            raise RpcError(NOT_FOUND, "Profile not found", {"profile": params.profile}) from None
        agent = ReActAgent(LLM(settings), tools, profile, max_steps=settings.max_steps)
        try:
            result = agent.run(params.question)
        except (AgentStopped, RetryDepthExceeded) as error:
            raise RpcError(STOP_CODES.get(type(error), AGENT_STOPPED), str(error)) from None
        return {"answer": result.answer, "steps": result.steps, "profile": profile.name}

    dispatcher.register("system.ping", NoParams, ping)
    dispatcher.register("shipment.get", ShipmentParams, shipment_get)
    dispatcher.register("agent.ask", AskParams, agent_ask)
    return dispatcher


def create_app() -> FastAPI:
    """Build the web application (uvicorn calls this when the server starts)."""
    app = FastAPI(title="Sovereign HQ", version=__version__)
    dispatcher = build_dispatcher(get_settings())

    @app.post("/rpc")
    async def rpc(request: Request) -> Response:
        body = await request.body()
        reply = await run_in_threadpool(dispatcher.handle_text, body)
        if reply is None:
            return Response(status_code=204)
        return JSONResponse(reply)

    return app
