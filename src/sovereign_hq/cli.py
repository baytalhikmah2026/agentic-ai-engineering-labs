"""The sovereign-hq command line."""

import platform
from typing import Annotated

import typer
import uvicorn
from ollama import Client
from pydantic import ValidationError
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from sovereign_hq import __version__
from sovereign_hq.agent.briefing import write_brief
from sovereign_hq.agent.guards import AgentStopped
from sovereign_hq.agent.profiles import list_profiles, load_profile
from sovereign_hq.agent.react import ReActAgent
from sovereign_hq.agent.tools import build_tools
from sovereign_hq.core.retry import RetryDepthExceeded
from sovereign_hq.core.seed import SeedData
from sovereign_hq.core.settings import get_settings
from sovereign_hq.llm.client import LLM
from sovereign_hq.llm.structured import StructuredOutputError

app = typer.Typer(help="Sovereign HQ: Caravan Logistics' digital headquarters of AI agents.")
console = Console()


@app.callback()
def main() -> None:
    """Sovereign HQ command line."""


@app.command()
def check() -> None:
    """Check the settings, the Ollama server and the two models."""
    try:
        settings = get_settings()
    except ValidationError as error:
        console.print("[bold red]Settings are not valid. Sovereign HQ will not start.[/]")
        for problem in error.errors():
            name = ".".join(str(part) for part in problem["loc"])
            console.print(f"  [red]✗[/] {name}: {problem['msg']}")
        raise typer.Exit(code=1) from None

    table = Table(title=f"Sovereign HQ {__version__} pre-flight check")
    table.add_column("Item")
    table.add_column("Value")
    table.add_column("Status")
    table.add_row("Python", platform.python_version(), "[green]OK[/]")
    table.add_row("Settings", "loaded", "[green]OK[/]")

    host = str(settings.ollama_host).rstrip("/")
    try:
        models = Client(host=host, timeout=settings.request_timeout).list().models
    except ConnectionError:
        table.add_row("Ollama", host, "[red]NOT REACHABLE[/]")
        console.print(table)
        raise typer.Exit(code=1) from None
    table.add_row("Ollama", host, "[green]OK[/]")

    installed = {m.model for m in models}
    missing = False
    for wanted in (settings.chat_model, settings.embed_model):
        ok = wanted in installed
        missing = missing or not ok
        table.add_row("Model", wanted, "[green]OK[/]" if ok else "[red]NOT PULLED[/]")
    console.print(table)
    if missing:
        raise typer.Exit(code=1)
    console.print("[bold green]All systems go.[/]")


def show_event(kind: str, text: str) -> None:
    """Print each step of the agent's reasoning while it works."""
    colours = {"model": "yellow", "repair": "red"}
    console.print(Panel(text, title=kind, border_style=colours.get(kind, "cyan")))


@app.command()
def ask(
    question: str,
    profile: Annotated[str, typer.Option("--profile", "-p", help="Personnel file name")] = (
        "dispatcher"
    ),
) -> None:
    """Ask one of the agents a question about Caravan Logistics' shipments."""
    settings = get_settings()
    tools = build_tools(SeedData(settings.data_dir))
    agent_profile = load_profile(profile, settings.profiles_dir)
    agent = ReActAgent(
        LLM(settings), tools, agent_profile, max_steps=settings.max_steps, on_event=show_event
    )
    console.print(f"[bold]{agent_profile.role}[/] ({agent_profile.name}) is working on it...")
    try:
        result = agent.run(question)
    except (AgentStopped, RetryDepthExceeded) as error:
        console.print(Panel(str(error), title="Agent stopped", border_style="red"))
        raise typer.Exit(code=1) from None
    console.print(
        Panel(result.answer, title=f"Final answer after {result.steps} step(s)", style="bold")
    )


@app.command()
def serve() -> None:
    """Start the JSON-RPC 2.0 server at http://<api_host>:<api_port>/rpc."""
    settings = get_settings()
    uvicorn.run(
        "sovereign_hq.api:create_app", factory=True, host=settings.api_host, port=settings.api_port
    )


@app.command()
def profiles() -> None:
    """List the agents' personnel files."""
    table = Table(title="Personnel files")
    table.add_column("Name")
    table.add_column("Role")
    table.add_column("Allowed tools")
    for item in list_profiles(get_settings().profiles_dir):
        table.add_row(item.name, item.role, ", ".join(item.allowed_tools))
    console.print(table)


@app.command()
def brief(shipment_id: str) -> None:
    """Write a structured brief (validated JSON) about one shipment."""
    settings = get_settings()
    shipment = SeedData(settings.data_dir).shipments.get(shipment_id.strip().upper())
    if shipment is None:
        console.print(f"[red]No shipment with ID {shipment_id}.[/]")
        raise typer.Exit(code=1)
    try:
        report = write_brief(LLM(settings), shipment, on_repair=lambda p: show_event("repair", p))
    except StructuredOutputError as error:
        console.print(f"[red]{error}[/]")
        raise typer.Exit(code=1) from None
    console.print_json(report.model_dump_json())
