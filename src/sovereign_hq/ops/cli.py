"""`sovereign-hq ops ...`: AgentOps, watching, judging and measuring the agents (Module 7)."""

from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from sovereign_hq.core.settings import get_settings
from sovereign_hq.llm.budget import TokenBudget
from sovereign_hq.llm.client import LLM
from sovereign_hq.ops.mission import run_quote_round
from sovereign_hq.ops.tracing import TRACER_NAME, make_provider, read_spans

ops_app = typer.Typer(help="AgentOps: traces, evaluations and costs of the agents.")
console = Console()


@ops_app.command("mission")
def ops_mission(
    phoenix: Annotated[bool, typer.Option(help="Also send the spans to Phoenix")] = True,
) -> None:
    """Run the traced quote round: Dana and Omar on three shipments, one trace."""
    settings = get_settings()
    provider = make_provider(settings, phoenix=phoenix)
    tracer = provider.get_tracer(TRACER_NAME)

    def make_llm() -> LLM:
        return LLM(settings, budget=TokenBudget(settings.token_budget))

    try:
        result = run_quote_round(settings, tracer, make_llm)
    finally:
        provider.shutdown()  # sends the last spans before the program ends
    table = Table(title=f"Quote round, trace {result.trace_id}")
    for column in ("Shipment", "Agent", "Status", "LLM calls", "Answer"):
        table.add_column(column)
    for run in result.runs:
        table.add_row(
            run.shipment_id, run.profile, run.status, str(run.llm_calls), run.answer[:60]
        )
    console.print(table)
    console.print(f"{result.llm_calls} model calls in one trace.")
    if phoenix:
        console.print(f"Open {settings.phoenix_url} → project {settings.phoenix_project}.")


@ops_app.command("causal")
def ops_causal(trace_id: Annotated[str | None, typer.Argument()] = None) -> None:
    """Show which model call's output went into which later call's prompt (newest trace)."""
    spans = read_spans(get_settings().spans_dir, trace_id)
    by_id = {span["span_id"]: span for span in spans}
    llm_calls = [span for span in spans if span["name"] == "llm.chat"]
    number = {span["span_id"]: index for index, span in enumerate(llm_calls, start=1)}
    table = Table(title=f"Causal linkage map, trace {spans[0]['trace_id']}")
    for column in ("Call", "Agent run", "Fed by", "Tokens", "ms"):
        table.add_column(column)
    for index, span in enumerate(llm_calls, start=1):
        parent = by_id.get(span["parent_id"] or "", {})
        fed_by = ", ".join(f"#{number[link]}" for link in span["links"] if link in number)
        tokens = span["attributes"].get("llm.token_count.total", 0)
        table.add_row(
            f"#{index}",
            f"{parent.get('name', '?')} {parent.get('attributes', {}).get('shq.shipment_id', '')}",
            fed_by or "(start of the run)",
            str(tokens),
            str(span["duration_ms"]),
        )
    console.print(table)
