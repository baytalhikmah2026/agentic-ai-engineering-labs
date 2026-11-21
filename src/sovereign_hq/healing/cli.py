"""`sovereign-hq heal ...`: the self-healing commands of Module 8."""

from pathlib import Path
from typing import Annotated

import typer
from phoenix.otel import OpenInferenceSpanKindValues
from rich.console import Console
from rich.table import Table

from sovereign_hq.core.seed import SeedData
from sovereign_hq.core.settings import get_settings
from sovereign_hq.healing.classify import classify, load_contracts, load_events
from sovereign_hq.llm.client import LLM
from sovereign_hq.ops.tracing import TRACER_NAME, make_provider, step_span

heal_app = typer.Typer(help="Self-healing: classify failures, repair them, roll back safely.")
console = Console()
CHAIN = OpenInferenceSpanKindValues.CHAIN.value


@heal_app.command("classify")
def heal_classify(
    file: Annotated[Path | None, typer.Option(help="JSON file with a list of failures")] = None,
    model: Annotated[bool, typer.Option(help="Ask the model about cases no rule knows")] = True,
    phoenix: Annotated[bool, typer.Option(help="Also send the spans to Phoenix")] = False,
) -> None:
    """Sort failures into classes and show which healing step each one goes to."""
    settings = get_settings()
    seed = SeedData(settings.data_dir)
    known_ids = set(seed.shipments) | set(seed.carriers)
    contracts = load_contracts(settings.contracts_dir)
    events = load_events(file or settings.failures_file)
    llm = LLM(settings) if model else None
    provider = make_provider(settings, phoenix=phoenix)
    tracer = provider.get_tracer(TRACER_NAME)
    diagnoses = []
    try:
        for event in events:
            with step_span(tracer, "heal.classify", CHAIN, event.message) as span:
                diagnosis = classify(event, contracts, known_ids, llm)
                span.set_attribute("shq.failure_id", event.id)
                span.set_attribute("shq.failure_class", diagnosis.failure_class)
                span.set_attribute("shq.route", diagnosis.route)
                span.set_attribute("shq.decided_by", diagnosis.decided_by)
            diagnoses.append(diagnosis)
    finally:
        provider.shutdown()  # sends the last spans before the program ends
    table = Table(title=f"{len(diagnoses)} failures classified")
    for column in ("ID", "Source", "Class", "By", "Healing step", "Reason"):
        table.add_column(column)
    for event, diagnosis in zip(events, diagnoses, strict=True):
        table.add_row(
            event.id,
            event.source,
            diagnosis.failure_class,
            diagnosis.decided_by,
            diagnosis.route,
            diagnosis.reason,
        )
    console.print(table)
