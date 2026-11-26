"""`sovereign-hq fed ...`: the federation commands of Module 9."""

import asyncio
import json
from datetime import UTC, datetime
from typing import Annotated

import httpx
import jwt
import typer
import uvicorn
from fastapi import FastAPI
from rich.console import Console
from rich.table import Table

from sovereign_hq.core.seed import SeedData
from sovereign_hq.core.settings import Settings, get_settings
from sovereign_hq.federation.card import card_json, hq_card, sign_card
from sovereign_hq.federation.carrier import CarrierDesk, partner_card
from sovereign_hq.federation.deals import DealLedger
from sovereign_hq.federation.discovery import ask_agent, crawl
from sovereign_hq.federation.keys import agent_key
from sovereign_hq.federation.negotiation import Decline, load_partner, probe_for
from sovereign_hq.federation.requester import PartnerProblem, request_bid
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


@fed_app.command("partner")
def fed_partner(
    partner_id: Annotated[str, typer.Argument(help="A file name in agents/partners, no .yaml")],
    port: Annotated[int | None, typer.Option(help="Port to listen on")] = None,
    host: Annotated[str, typer.Option(help="Address to listen on")] = "127.0.0.1",
) -> None:
    """Run a partner carrier's agent: signed card and a freight desk for PROBEs."""
    settings = get_settings()
    profile = load_partner(settings.partners_dir, partner_id)
    key = agent_key(settings.federation_dir, profile.partner_id)
    card = sign_card(partner_card(profile), key, profile.public_url)
    desk = CarrierDesk(profile, key, say=console.print)
    listen_port = port or int(profile.public_url.rsplit(":", 1)[1])
    console.print(f"{profile.name} ({profile.country}) at {profile.public_url}")
    uvicorn.run(build_app(card, desk, key.public_key()), host=host, port=listen_port)


@fed_app.command("probe")
def fed_probe(
    url: Annotated[str, typer.Argument(help="Base URL of the partner's agent")],
    shipment: Annotated[str, typer.Option(help="Seed shipment to move")] = "SHP-1003",
    max_price: Annotated[float | None, typer.Option(help="Our budget in EUR")] = None,
    deadline_days: Annotated[float, typer.Option(help="Days until it must arrive")] = 21,
) -> None:
    """Send a PROBE to a partner and keep its signed BID in the deal ledger."""
    settings = get_settings()
    row = SeedData(settings.data_dir).shipments.get(shipment)
    if row is None:
        console.print(f"[red]No shipment {shipment} in the seed data.[/]")
        raise typer.Exit(code=1)
    probe = probe_for(row, deadline_days, max_price)
    console.print(
        f"PROBE {probe.probe_id}: {probe.origin} -> {probe.destination}, {probe.weight_kg} kg, "
        f"cold chain {'yes' if probe.temperature_controlled else 'no'}"
    )
    try:
        result, token = asyncio.run(request_bid(url, probe))
    except (PartnerProblem, jwt.InvalidTokenError, KeyError, httpx.HTTPError) as error:
        console.print(f"[red]No deal: {error}[/]")
        raise typer.Exit(code=1) from error
    if isinstance(result, Decline):
        console.print(f"[yellow]DECLINE from {result.provider}:[/] {result.reason}")
        return
    DealLedger(settings.deals_file).record_offer(url, result, token)
    console.print(
        f"[green]BID {result.bid_id}[/] from {result.provider}: {result.price_eur:.2f} EUR, "
        f"pickup {result.pickup_at:%Y-%m-%d %H:%M}, arrival {result.eta:%Y-%m-%d %H:%M} UTC, "
        f"on time {result.on_time_pct:g}%, penalty {result.penalty_eur_per_hour:g} EUR/hour late, "
        f"valid until {result.expires_at:%H:%M:%S} UTC (signature verified)"
    )


@fed_app.command("deals")
def fed_deals() -> None:
    """Every offer we received and where it stands."""
    ledger = DealLedger(get_settings().deals_file)
    ledger.refresh(datetime.now(UTC))
    table = Table(title="Deal ledger")
    for column in ("Bid", "Partner", "Lane", "Price EUR", "Valid until (UTC)", "State"):
        table.add_column(column)
    for bid_id, deal in ledger.deals.items():
        bid = ledger.bid(bid_id)
        table.add_row(
            bid_id,
            bid.provider,
            f"{bid.origin} -> {bid.destination}",
            f"{bid.price_eur:.2f}",
            f"{bid.expires_at:%Y-%m-%d %H:%M}",
            deal["state"],
        )
    console.print(table)
