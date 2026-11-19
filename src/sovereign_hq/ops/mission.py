"""A traced mission: the quote round, where two agents work through several shipments.

For each shipment, Dana (dispatcher) plans the carrier and Omar (customs clerk) lists the
customs rules. With three shipments that is usually 15 to 25 model calls, all in one trace.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from opentelemetry import trace
from opentelemetry.trace import format_trace_id
from phoenix.otel import OpenInferenceSpanKindValues, SpanAttributes

from sovereign_hq.agent.approvals import ApprovalStore
from sovereign_hq.agent.guards import AgentStopped
from sovereign_hq.agent.profiles import load_profile
from sovereign_hq.agent.react import ReActAgent
from sovereign_hq.agent.toolbox import build_toolbox
from sovereign_hq.core.settings import Settings
from sovereign_hq.llm.budget import BudgetExceeded
from sovereign_hq.memory.core import CoreMemory
from sovereign_hq.ops.costs import cost_task
from sovereign_hq.ops.tracing import TracedLLM, step_span, traced_tools

QUOTE_ROUND = ("SHP-1003", "SHP-1004", "SHP-1010")
QUESTIONS = {
    "dispatcher": (
        "Plan the dispatch of {shipment_id}: look up the shipment, list the carriers that can "
        "take it, and recommend one with the reason. Do not book anything."
    ),
    "customs_clerk": (
        "Which customs rules apply to shipment {shipment_id}? Look up the shipment, then the "
        "rule for its destination country."
    ),
}
UNITS = {"dispatcher": "dispatch", "customs_clerk": "customs"}  # the business unit of each agent


@dataclass(frozen=True)
class RunSummary:
    shipment_id: str
    profile: str
    status: str
    llm_calls: int
    answer: str


@dataclass(frozen=True)
class MissionResult:
    trace_id: str
    runs: list[RunSummary]

    @property
    def llm_calls(self) -> int:
        return sum(run.llm_calls for run in self.runs)


def run_quote_round(
    settings: Settings,
    tracer: trace.Tracer,
    make_llm: Callable[[], Any],
    shipments: tuple[str, ...] = QUOTE_ROUND,
    user: str = "ops",
) -> MissionResult:
    """Run both agents on every shipment inside one mission span, and summarise each run."""
    runs: list[RunSummary] = []
    chain = OpenInferenceSpanKindValues.CHAIN.value
    agent_kind = OpenInferenceSpanKindValues.AGENT.value
    with step_span(tracer, "mission.quote_round", chain, ", ".join(shipments)) as mission:
        trace_id = format_trace_id(mission.get_span_context().trace_id)
        for shipment_id in shipments:
            for profile_name, question in QUESTIONS.items():
                profile = load_profile(profile_name, settings.profiles_dir)
                llm = TracedLLM(make_llm(), tracer)
                agent = ReActAgent(
                    llm,  # type: ignore[arg-type]
                    traced_tools(build_toolbox(settings, user, profile), tracer),
                    profile,
                    max_steps=settings.max_steps,
                    approvals=ApprovalStore(settings.state_db),
                    memory=CoreMemory(settings.state_db, user).render,
                )
                text = question.format(shipment_id=shipment_id)
                with step_span(tracer, f"agent.{profile_name}", agent_kind, text) as span:
                    span.set_attribute("shq.shipment_id", shipment_id)
                    task_id = f"quote-{shipment_id}-{profile_name}"
                    span.set_attribute("shq.task_id", task_id)
                    try:
                        with cost_task(task_id, UNITS[profile_name]):
                            result = agent.run(text)
                        status, answer = result.status, result.answer
                    except (AgentStopped, BudgetExceeded) as error:
                        status, answer = "stopped", str(error)
                        span.set_status(trace.StatusCode.ERROR, answer)
                    span.set_attribute(SpanAttributes.OUTPUT_VALUE, answer)
                runs.append(RunSummary(shipment_id, profile_name, status, llm.calls, answer))
        mission.set_attribute(SpanAttributes.OUTPUT_VALUE, f"{len(runs)} agent runs")
    return MissionResult(trace_id, runs)
