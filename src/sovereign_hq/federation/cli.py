"""`sovereign-hq fed ...`: the federation commands of Module 9."""

import asyncio
import json
from typing import Annotated

import typer
import uvicorn
from fastapi import FastAPI
from rich.console import Console
from rich.table import Table

from sovereign_hq.core.seed import SeedData
from sovereign_hq.core.settings import Settings, get_settings
from sovereign_hq.federation.card import card_json, hq_card, sign_card
from sovereign_hq.federation.discovery import ask_agent, crawl
from sovereign_hq.federation.keys import agent_key
from sovereign_hq.federation.server import TrackingDesk, build_app

fed_app = typer.Typer(help="Federation: talk to partner companies' agents over A2A.")
console = Console()


def hq_app(settings: Settings) -> FastAPI:
    """Caravan HQ as an A2A agent: signed card, public keys, tracking desk."""
    key = agent_key(settings.federation_dir, "hq")
    card = sign_card(hq_card(settings.a2a_public_url), key, settings.a2a_public_url)
    desk = TrackingDesk(SeedData(settings.data_dir).shipments)
    return build_app(card, desk, key.public_key())


@fed_app.command("card")
def fed_card() -> None:
    """Print HQ's signed agent card as JSON."""
    settings = get_settings()
    key = agent_key(settings.federation_dir, "hq")
    card = sign_card(hq_card(settings.a2a_public_url), key, settings.a2a_public_url)
    console.print_json(json.dumps(card_json(card)))


@fed_app.command("serve")
def fed_serve() -> None:
    """Run Caravan HQ as an A2A agent at http://<a2a_host>:<a2a_port>."""
    settings = get_settings()
    uvicorn.run(hq_app(settings), host=settings.a2a_host, port=settings.a2a_port)


@fed_app.command("discover")
def fed_discover(urls: Annotated[list[str], typer.Argument(help="Base URLs of agents")]) -> None:
    """Read each agent's card, check its signature, and show what it can do."""
    table = Table(title="Agents found")
    for column in ("Agent", "Organization", "Country", "Skills", "Signature"):
        table.add_column(column)
    for found in asyncio.run(crawl(urls)):
        if not found.name:
            table.add_row(found.url, "", "", "", f"[red]{found.problem}[/]")
            continue
        signature = "[green]verified[/]" if found.verified else f"[red]{found.problem}[/]"
        table.add_row(
            found.name, found.organization, found.country, ", ".join(found.skills), signature
        )
    console.print(table)


@fed_app.command("ask")
def fed_ask(
    url: Annotated[str, typer.Argument(help="Base URL of the agent")],
    text: Annotated[str, typer.Argument(help="What to ask")],
) -> None:
    """Send one message to an agent over A2A and print its answer."""
    console.print(asyncio.run(ask_agent(url, text)))
