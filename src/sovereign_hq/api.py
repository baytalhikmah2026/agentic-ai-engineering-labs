"""The HTTP door of Sovereign HQ: one JSON-RPC 2.0 endpoint at /rpc."""

from collections.abc import Callable
from typing import Any, Literal

from fastapi import FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from sovereign_hq import __version__
from sovereign_hq.agent.approvals import ApprovalStore
from sovereign_hq.agent.guards import AgentStopped, LoopDetected, StepLimitExceeded
from sovereign_hq.agent.profiles import load_profile
from sovereign_hq.agent.react import AgentResult, ReActAgent
from sovereign_hq.agent.toolbox import build_toolbox
from sovereign_hq.core.retry import RetryDepthExceeded
from sovereign_hq.core.seed import SeedData
from sovereign_hq.core.settings import Settings, get_settings
from sovereign_hq.llm.budget import BudgetExceeded, TokenBudget
from sovereign_hq.llm.client import LLM
from sovereign_hq.memory.core import CoreMemory
from sovereign_hq.protocol.jsonrpc import (
    AGENT_STOPPED,
    BUDGET_EXCEEDED,
    INVALID_STATE,
    LOOP_DETECTED,
    NOT_FOUND,
    STEP_LIMIT,
    Dispatcher,
    RpcError,
)

STOP_CODES = {
    StepLimitExceeded: STEP_LIMIT,
    LoopDetected: LOOP_DETECTED,
    BudgetExceeded: BUDGET_EXCEEDED,
}


class NoParams(BaseModel):
    pass


class ShipmentParams(BaseModel):
    shipment_id: str = Field(pattern=r"^SHP-\d{4}$")


class AskParams(BaseModel):
    question: str = Field(min_length=3)
    profile: str = "dispatcher"


class DecideParams(BaseModel):
    approval_id: str = Field(pattern=r"^apv-[0-9a-f]{8}$")
    decision: Literal["approve", "reject"]
    reason: str = ""
    changes: dict[str, str] = Field(default_factory=dict)


# Calls over JSON-RPC come from other systems, which share one core memory.
API_USER = "api"


def build_dispatcher(settings: Settings) -> Dispatcher:
    """Register every JSON-RPC method Sovereign HQ offers."""
    seed = SeedData(settings.data_dir)
    tools = build_toolbox(settings, API_USER)
    store = ApprovalStore(settings.state_db)
    dispatcher = Dispatcher()

    def make_agent(profile_name: str) -> ReActAgent:
        try:
            profile = load_profile(profile_name, settings.profiles_dir)
        except FileNotFoundError:
            raise RpcError(NOT_FOUND, "Profile not found", {"profile": profile_name}) from None
        budget = TokenBudget(settings.token_budget, settings.price_per_1k_tokens)
        return ReActAgent(
            LLM(settings, budget=budget),
            tools,
            profile,
            max_steps=settings.max_steps,
            approvals=store,
            memory=CoreMemory(settings.state_db, API_USER).render,
        )

    def outcome(agent: ReActAgent, run: Callable[[], AgentResult]) -> dict[str, Any]:
        try:
            result = run()
        except (AgentStopped, RetryDepthExceeded, BudgetExceeded) as error:
            raise RpcError(STOP_CODES.get(type(error), AGENT_STOPPED), str(error)) from None
        budget = agent.llm.budget
        assert budget is not None
        return {
            "status": result.status,
            "answer": result.answer,
            "steps": result.steps,
            "approval_id": result.approval_id,
            "profile": agent.profile.name,
            "usage": {"tokens": budget.used, "budget": budget.max_tokens, "cost": budget.cost},
        }

    def ping(_: NoParams) -> dict[str, Any]:
        return {"pong": True, "version": __version__}

    def shipment_get(params: ShipmentParams) -> dict[str, str]:
        row = seed.shipments.get(params.shipment_id)
        if row is None:
            raise RpcError(NOT_FOUND, "Shipment not found", {"shipment_id": params.shipment_id})
        return row

    def agent_ask(params: AskParams) -> dict[str, Any]:
        agent = make_agent(params.profile)
        return outcome(agent, lambda: agent.run(params.question))

    def approval_list(_: NoParams) -> list[dict[str, Any]]:
        return [
            {
                "approval_id": item.approval_id,
                "profile": item.profile,
                "action": item.action,
                "action_input": item.action_input,
                "created_at": item.created_at,
            }
            for item in store.pending()
        ]

    def approval_decide(params: DecideParams) -> dict[str, Any]:
        approved = params.decision == "approve"
        try:
            approval = store.decide(params.approval_id, approved, params.reason, params.changes)
        except KeyError:
            missing = {"approval_id": params.approval_id}
            raise RpcError(NOT_FOUND, "Approval not found", missing) from None
        except ValueError as error:
            raise RpcError(INVALID_STATE, str(error)) from None
        agent = make_agent(approval.profile)
        return outcome(agent, lambda: agent.resume(approval))

    dispatcher.register("system.ping", NoParams, ping)
    dispatcher.register("shipment.get", ShipmentParams, shipment_get)
    dispatcher.register("agent.ask", AskParams, agent_ask)
    dispatcher.register("approval.list", NoParams, approval_list)
    dispatcher.register("approval.decide", DecideParams, approval_decide)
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
