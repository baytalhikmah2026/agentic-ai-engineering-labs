"""The sovereign-hq command line."""

import platform

import typer
from ollama import Client
from pydantic import ValidationError
from rich.console import Console
from rich.table import Table

from sovereign_hq import __version__
from sovereign_hq.core.settings import get_settings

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
