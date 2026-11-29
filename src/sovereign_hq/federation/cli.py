"""`sovereign-hq fed ...`: the federation commands of Module 9."""

import asyncio
import json
import ssl
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, cast

import httpx
import jwt
import typer
import uvicorn
from a2a.types import TaskState
from a2a.utils.errors import A2AError
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from google.protobuf.json_format import MessageToDict
from rich.console import Console
from rich.markdown import Markdown
from rich.table import Table

from sovereign_hq.core.ids import new_id
from sovereign_hq.core.seed import SeedData
from sovereign_hq.core.settings import Settings, get_settings
from sovereign_hq.federation import coldchain
from sovereign_hq.federation.card import A2A_PATH, JWKS_PATH, card_json, hq_card, sign_card
from sovereign_hq.federation.carrier import CarrierDesk, partner_card
from sovereign_hq.federation.connect import credentials_file, pki_dir, tls_context
from sovereign_hq.federation.contract import load_contract, save_contract, verify_contract
from sovereign_hq.federation.deals import DealLedger
from sovereign_hq.federation.discovery import ask_agent, crawl
from sovereign_hq.federation.keys import agent_key, key_from_jwks
from sovereign_hq.federation.negotiation import REQUESTER, Decline, load_partner, probe_for
from sovereign_hq.federation.oauth import BearerAuth, ClientRegistry, idp_app
from sovereign_hq.federation.pki import days_left, init_pki, load_cert, needs_rotation, rotate
from sovereign_hq.federation.poe import WORKLOAD, PlatformPins, check_proof
from sovereign_hq.federation.registry import (
    RegistryError,
    RegistryStore,
    find_agents,
    publish_review,
    register_agent,
    registry_app,
)
from sovereign_hq.federation.reputation import Outcome, Review, ReviewLedger, sign_review
from sovereign_hq.federation.requester import (
    PartnerProblem,
    accept_offer,
    report_damage,
    request_bid,
    request_proof,
)
from sovereign_hq.federation.server import TrackingDesk, build_app
from sovereign_hq.federation.trip import plan_trip
from sovereign_hq.federation.ux import UserPrefs
from sovereign_hq.sovereign.brand import DID_PATH, brand_manifest, did_document, did_web, load_yaml
from sovereign_hq.trust.attestation import TrustPolicy, Verifier
from sovereign_hq.trust.hardware import measure

fed_app = typer.Typer(help="Federation: talk to partner companies' agents over A2A.")
pki_app = typer.Typer(help="The federation's certificates for mutual TLS.")
fed_app.add_typer(pki_app, name="pki")
console = Console()


def hq_app(settings: Settings) -> FastAPI:
    """Caravan HQ as an A2A agent: signed card, public keys, tracking desk, DID and brand."""
    key = agent_key(settings.federation_dir, "hq")
    card = sign_card(hq_card(settings.a2a_public_url), key, settings.a2a_public_url)
    desk = TrackingDesk(SeedData(settings.data_dir).shipments)
    app = build_app(card, desk, key.public_key())
    brand = load_yaml(settings.brand_dir / "brand.yaml")
    did = did_web(settings.a2a_public_url)
    document = did_document(did, key.public_key(), settings.a2a_public_url, brand["website"])
    manifest = brand_manifest(brand, did)
    app.add_api_route(DID_PATH, lambda: document, methods=["GET"])
    app.add_api_route(
        "/brand.jsonld",
        lambda: JSONResponse(manifest, media_type="application/ld+json"),
        methods=["GET"],
    )
    return app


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
    secure: Annotated[bool, typer.Option(help="Require mutual TLS and OAuth tokens")] = False,
    public_url: Annotated[str | None, typer.Option(help="Address to put on the card")] = None,
) -> None:
    """Run a partner carrier's agent: signed card and a freight desk for PROBEs."""
    settings = get_settings()
    profile = load_partner(settings.partners_dir, partner_id)
    if public_url:
        profile = profile.model_copy(update={"public_url": public_url.rstrip("/")})
    key = agent_key(settings.federation_dir, profile.partner_id)
    card = sign_card(partner_card(profile), key, profile.public_url)
    trust_dir = settings.federation_dir / "trust" / profile.partner_id
    desk = CarrierDesk(profile, key, say=console.print, trust_dir=trust_dir)
    listen_port = port or int(profile.public_url.rsplit(":", 1)[1])
    console.print(f"{profile.name} ({profile.country}) at {profile.public_url}")
    if not secure:
        uvicorn.run(build_app(card, desk, key.public_key()), host=host, port=listen_port)
        return
    issuer = settings.a2a_idp_url.rstrip("/")
    published = httpx.get(issuer + JWKS_PATH, verify=tls_context(client_cert=False)).json()
    idp_key = key_from_jwks(published, published["keys"][0]["kid"])
    auth = BearerAuth(idp_key, issuer, protected={A2A_PATH})
    pki = pki_dir()
    uvicorn.run(
        build_app(card, desk, key.public_key(), auth),
        host=host,
        port=listen_port,
        ssl_keyfile=str(pki / "server.key"),
        ssl_certfile=str(pki / "server.crt"),
        ssl_ca_certs=str(pki / "ca.crt"),
        ssl_cert_reqs=ssl.CERT_REQUIRED,  # no client certificate, no connection
    )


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


@fed_app.command("accept")
def fed_accept(bid_id: Annotated[str, typer.Argument(help="A bid from `fed deals`")]) -> None:
    """Accept an open BID: sign the contract, get the partner's countersignature, keep both."""
    settings = get_settings()
    ledger = DealLedger(settings.deals_file)
    ledger.refresh(datetime.now(UTC))
    deal = ledger.deals.get(bid_id)
    if deal is None or deal["state"] != "offered":
        state = deal["state"] if deal else "unknown"
        console.print(f"[red]Can't accept {bid_id}: it is {state}.[/]")
        raise typer.Exit(code=1)
    key = agent_key(settings.federation_dir, "hq")
    try:
        contract = asyncio.run(accept_offer(deal["partner_url"], ledger.bid(bid_id), key))
    except (PartnerProblem, KeyError, httpx.HTTPError) as error:
        console.print(f"[red]No contract: {error}[/]")
        raise typer.Exit(code=1) from error
    ledger.move(bid_id, "accepted")
    path = save_contract(settings.signed_contracts_dir, contract)
    terms = contract.terms
    console.print(
        f"[green]Contract {terms.contract_id}[/]: {terms.origin} -> {terms.destination}, "
        f"{terms.price_cents / 100:.2f} {terms.currency}, deliver by {terms.deliver_by}"
    )
    console.print(f"Fingerprint (SHA-256): {contract.fingerprint}")
    console.print(f"Signed by {terms.requester}, countersigned by {terms.provider}. Saved: {path}")


@fed_app.command("contract")
def fed_contract(path: Annotated[Path, typer.Argument(help="A saved contract file")]) -> None:
    """Check a saved contract offline: canonical terms, fingerprint and both signatures."""
    contract = load_contract(path)
    table = Table(title=f"Contract {contract.terms.contract_id}")
    table.add_column("Term")
    table.add_column("Value")
    for name, value in contract.terms.model_dump().items():
        table.add_row(name, str(value))
    console.print(table)
    problems = verify_contract(contract)
    if problems:
        console.print(f"[red]Not valid: {'; '.join(problems)}[/]")
        raise typer.Exit(code=1)
    digest = contract.fingerprint[:16]
    console.print(f"[green]Valid:[/] fingerprint {digest}... and both signatures hold.")


@fed_app.command("registries")
def fed_registries(
    port: Annotated[int, typer.Option(help="Port for both registries")] = 8310,
) -> None:
    """Run two peered regional registries, eu and gcc, at /eu and /gcc on one port."""
    settings = get_settings()
    base = f"http://localhost:{port}"
    app = FastAPI(title="Regional agent registries")
    for name, peer in (("eu", "gcc"), ("gcc", "eu")):
        store = RegistryStore(settings.federation_dir / f"registry-{name}.json")
        app.mount(f"/{name}", registry_app(name, f"{base}/{name}", store, [f"{base}/{peer}"]))
    console.print(f"Registries: {base}/eu (peer: gcc) and {base}/gcc (peer: eu)")
    uvicorn.run(app, host=settings.a2a_host, port=port)


@fed_app.command("list")
def fed_list(
    registry: Annotated[str, typer.Argument(help="Registry URL, e.g. http://localhost:8310/gcc")],
    agent: Annotated[str, typer.Argument(help="Base URL of the agent to list")],
) -> None:
    """Ask a registry to list an agent; it checks the signed card first."""
    try:
        listing = register_agent(registry, agent)
    except (RegistryError, httpx.HTTPError) as error:
        console.print(f"[red]{error}[/]")
        raise typer.Exit(code=1) from error
    console.print(f"[green]Listed[/] {listing.name} ({listing.country}) in {listing.registry}.")


@fed_app.command("find")
def fed_find(
    registry: Annotated[str, typer.Argument(help="The registry to ask first")],
    skill: Annotated[str, typer.Option(help="Skill ID, e.g. freight-quote")] = "",
    lane: Annotated[str, typer.Option(help="e.g. 'Antwerp BE->Riyadh SA'")] = "",
    country: Annotated[str, typer.Option(help="Two-letter country code")] = "",
    hops: Annotated[int, typer.Option(help="How far to ask peer registries (0-3)")] = 1,
    min_score: Annotated[float, typer.Option(help="Lowest trust score to show (0-1)")] = 0.0,
) -> None:
    """Search the federation of registries for agents, the most trusted first."""
    table = Table(title="Agents in the federation")
    for column in ("Agent", "Country", "Listed in", "URL", "Lanes", "Trust (reviews)"):
        table.add_column(column)
    for item in find_agents(registry, skill, lane, country, hops, min_score):
        lanes = [tag.removeprefix("lane:") for tag in item.tags if tag.startswith("lane:")]
        trust = f"{item.reputation:.2f} ({item.reviews})"
        table.add_row(item.name, item.country, item.registry, item.url, "\n".join(lanes), trust)
    console.print(table)


@fed_app.command("trip")
def fed_trip(
    registry: Annotated[str, typer.Argument(help="The registry to ask first")],
    shipment: Annotated[str, typer.Option(help="Seed shipment whose lane we plan")] = "SHP-1001",
    via: Annotated[list[str] | None, typer.Option(help="Hub between legs (repeatable)")] = None,
    deadline_days: Annotated[float, typer.Option(help="Days until delivery")] = 14,
    book: Annotated[bool, typer.Option(help="Sign contracts for every leg")] = False,
    min_score: Annotated[float, typer.Option(help="Lowest trust score to use (0-1)")] = 0.4,
) -> None:
    """Plan a multi-country trip leg by leg through the registries, and book it with --book."""
    settings = get_settings()
    seed = SeedData(settings.data_dir)
    row = seed.shipments[shipment]
    stops = [row["origin"], *(via or ["Istanbul TR"]), row["destination"]]
    now = datetime.now(UTC)

    async def find(skill: str, lane: str) -> list[str]:
        listings = await asyncio.to_thread(find_agents, registry, skill, lane, "", 1, min_score)
        return [listing.url for listing in listings]

    plan = asyncio.run(
        plan_trip(
            stops,
            int(row["weight_kg"]),
            row["temperature_controlled"] == "true",
            now + timedelta(days=deadline_days),
            seed.customs_rules,
            now,
            find,
            request_bid,
        )
    )
    table = Table(title=f"Trip {' -> '.join(stops)}")
    for column in ("Leg", "Carrier", "Price EUR", "Pickup (UTC)", "Arrival (UTC)", "Refused"):
        table.add_column(column)
    for leg in plan.legs:
        refused = "; ".join(leg.refusals)
        if leg.chosen is None:
            table.add_row(f"{leg.origin} -> {leg.destination}", "-", "-", "-", "-", refused)
            continue
        bid = leg.chosen[1]
        table.add_row(
            f"{leg.origin} -> {leg.destination}",
            bid.provider,
            f"{bid.price_eur:.2f}",
            f"{bid.pickup_at:%m-%d %H:%M}",
            f"{bid.eta:%m-%d %H:%M}",
            refused,
        )
    console.print(table)
    if plan.delivered_at:
        delivered = f"{plan.delivered_at:%Y-%m-%d %H:%M}"
        console.print(f"Total {plan.total_eur:.2f} EUR, delivered after customs {delivered} UTC")
    console.print(f"Documents: {', '.join(plan.documents)}")
    if not plan.bookable:
        console.print(f"[red]Not bookable: {'; '.join(plan.problems)}[/]")
        raise typer.Exit(code=1)
    if not book:
        console.print("Plan only. Run again with --book to sign a contract for every leg.")
        return
    ledger = DealLedger(settings.deals_file)
    key = agent_key(settings.federation_dir, "hq")
    for leg in plan.legs:
        assert leg.chosen is not None
        url, bid, token = leg.chosen
        ledger.record_offer(url, bid, token)
        try:
            contract = asyncio.run(accept_offer(url, bid, key))
        except (PartnerProblem, KeyError, httpx.HTTPError) as error:
            console.print(f"[red]Booking stopped at {leg.origin} -> {leg.destination}: {error}[/]")
            raise typer.Exit(code=1) from error
        ledger.move(bid.bid_id, "accepted")
        path = save_contract(settings.signed_contracts_dir, contract)
        console.print(f"[green]Booked[/] {leg.origin} -> {leg.destination}, {bid.provider}: {path}")


@fed_app.command("claim")
def fed_claim(
    contract_file: Annotated[Path, typer.Argument(help="A saved contract with the carrier")],
    text: Annotated[str, typer.Option(help="What happened")] = (
        "One pallet arrived with a crushed corner and torn shrink wrap."
    ),
    photo: Annotated[Path | None, typer.Option(help="A PNG photo of the damage")] = None,
    voice: Annotated[Path | None, typer.Option(help="A WAV voice note")] = None,
    accessible: Annotated[bool, typer.Option(help="Screen reader: plain text only")] = False,
    machine: Annotated[bool, typer.Option(help="Answers for a program: JSON")] = False,
    dnd: Annotated[bool, typer.Option(help="Do Not Disturb: answer no requests")] = False,
) -> None:
    """Report damage to the carrier of a contract, in the formats you choose."""
    contract = load_contract(contract_file)
    prefs = UserPrefs(accessible=accessible, machine=machine, do_not_disturb=dnd)
    photo_bytes = photo.read_bytes() if photo else None
    voice_bytes = voice.read_bytes() if voice else None
    try:
        outcome = asyncio.run(report_damage(contract, text, prefs, photo_bytes, voice_bytes))
    except (A2AError, PartnerProblem, httpx.HTTPError) as error:
        console.print(f"[red]Claim not sent: {error}[/]")
        raise typer.Exit(code=1) from error
    task = outcome.task
    console.print(f"Task {task.id[:8]}: {TaskState.Name(task.status.state)}")
    if outcome.shift:
        wanted = ", ".join(outcome.shift.to)
        console.print(f"The carrier asked to switch to {wanted}: {outcome.shift.reason}")
    if outcome.note:
        console.print(f"[yellow]{outcome.note}[/]")
        return
    for artifact in task.artifacts:
        for part in artifact.parts:
            if part.HasField("data"):
                console.print_json(json.dumps(MessageToDict(part.data)))
            elif part.media_type == "text/markdown":
                console.print(Markdown(part.text))
            else:
                console.print(part.text)


@fed_app.command("review")
def fed_review(
    contract_file: Annotated[Path, typer.Argument(help="The contract the review is about")],
    outcome: Annotated[str, typer.Option(help="delivered, late, damaged or no_show")],
    registry: Annotated[list[str], typer.Option(help="Registry to tell (repeatable)")],
    hours_late: Annotated[int, typer.Option(help="How late, if late")] = 0,
    note: Annotated[str, typer.Option(help="A short comment")] = "",
) -> None:
    """Sign a review of a contract's carrier, chain it, and publish it to the registries."""
    settings = get_settings()
    contract = load_contract(contract_file)
    ledger = ReviewLedger(settings.federation_dir / "reviews.json")
    broken = ledger.broken_links()
    if broken:
        console.print(f"[red]Your review history was changed at {', '.join(broken)}.[/]")
        raise typer.Exit(code=1)
    draft = Review(
        review_id=new_id("rev"),
        contract=contract,
        reviewer=contract.terms.requester,
        subject_url=contract.terms.provider_url,
        outcome=cast(Outcome, outcome),
        hours_late=hours_late,
        note=note,
        issued_at=datetime.now(UTC).isoformat(timespec="seconds"),
        prev=ledger.head(contract.terms.requester),
    )
    review = sign_review(draft, agent_key(settings.federation_dir, "hq"))
    problems = ledger.add(review)
    if problems:
        console.print(f"[red]Review not kept: {'; '.join(problems)}[/]")
        raise typer.Exit(code=1)
    provider = contract.terms.provider
    console.print(f"Review {review.review_id} of {provider}: {outcome}, signed and chained")
    for url in registry:
        try:
            answer = publish_review(url, review)
        except (RegistryError, httpx.HTTPError) as error:
            console.print(f"[red]{url}: {error}[/]")
            continue
        trust = f"{answer['reputation']:.2f} ({answer['reviews']} reviews)"
        console.print(f"{url}: accepted, trust now {trust}")


@fed_app.command("prove")
def fed_prove(
    contract_file: Annotated[Path, typer.Argument(help="A booked contract with the carrier")],
) -> None:
    """Have the carrier run the cold-chain check in its enclave; pay only for proven work."""
    settings = get_settings()
    contract = load_contract(contract_file)
    url = contract.terms.provider_url
    expected = measure(Path(coldchain.__file__).read_bytes())
    verifier = Verifier(TrustPolicy(allowed_measurements={WORKLOAD: [expected]}, max_age_s=120))
    nonce = verifier.challenge()
    try:
        proof = asyncio.run(request_proof(contract, nonce))
    except (A2AError, PartnerProblem, httpx.HTTPError) as error:
        console.print(f"[red]No proof: {error}[/]")
        raise typer.Exit(code=1) from error
    platform = proof.quote().platform_key
    if not PlatformPins(settings.federation_dir / "platforms.json").pin(url, platform):
        console.print(f"[red]Payment held: {url} answered from a different chip than before.[/]")
        raise typer.Exit(code=1)
    verifier.policy.trusted_platforms.append(platform)
    problems = check_proof(proof, verifier, contract.fingerprint, nonce)
    table = Table(title=f"Cold-chain check for {contract.terms.contract_id}")
    table.add_column("Item")
    table.add_column("Value")
    for name, value in proof.result().items():
        table.add_row(name, str(value))
    manifest = proof.manifest()
    table.add_row("code measurement", f"{manifest.code_measurement[:16]}...")
    table.add_row("input hash", f"{manifest.input_hash[:16]}...")
    console.print(table)
    if problems:
        console.print(f"[red]Payment held: {'; '.join(problems)}[/]")
        raise typer.Exit(code=1)
    if not proof.result()["compliant"]:
        console.print("[yellow]Proof verified, but the cold chain broke: payment on hold.[/]")
        return
    console.print("[green]Proof verified:[/] our published check ran on the pinned chip.")
    console.print(f"Payment for {contract.terms.contract_id} released.")


@pki_app.command("init")
def pki_init() -> None:
    """Create the federation CA, a localhost server certificate and HQ's client certificate."""
    folder = pki_dir()
    init_pki(folder, REQUESTER, datetime.now(UTC))
    console.print(f"[green]Created[/] ca, server and client certificates in {folder}")


@pki_app.command("status")
def pki_status() -> None:
    """When each certificate expires, and whether it's due for renewal."""
    now = datetime.now(UTC)
    table = Table(title="Federation certificates")
    for column in ("Certificate", "Subject", "Expires (UTC)", "Days left", "Renew?"):
        table.add_column(column)
    for stem in ("ca", "server", "client"):
        cert = load_cert(pki_dir() / f"{stem}.crt")
        renew = "yes" if stem != "ca" and needs_rotation(cert, now) else "no"
        table.add_row(
            stem,
            cert.subject.rfc4514_string(),
            f"{cert.not_valid_after_utc:%Y-%m-%d %H:%M}",
            f"{days_left(cert, now):.1f}",
            renew,
        )
    console.print(table)


@pki_app.command("rotate")
def pki_rotate(
    days_ahead: Annotated[float, typer.Option(help="Pretend it is this many days later")] = 0,
) -> None:
    """Renew the server and client certificates that expire within a week."""
    later = datetime.now(UTC) + timedelta(days=days_ahead)
    renewed = rotate(pki_dir(), REQUESTER, later)
    if renewed:
        console.print(f"[green]Renewed:[/] {', '.join(renewed)}. Restart the agents that use them.")
    else:
        console.print("Nothing to renew: every certificate has more than a week left.")


@fed_app.command("oauth-register")
def fed_oauth_register(
    client_id: Annotated[str, typer.Argument(help="The agent's client ID")],
    scope: Annotated[list[str], typer.Option(help="A scope the agent may ask for (repeatable)")],
) -> None:
    """Register an agent with the identity provider; HQ's own secret is kept for HQ."""
    settings = get_settings()
    registry = ClientRegistry(settings.federation_dir / "oauth" / "clients.json")
    try:
        secret = registry.register(client_id, scope)
    except ValueError as error:
        console.print(f"[red]{error}[/]")
        raise typer.Exit(code=1) from error
    if client_id != REQUESTER:
        console.print(f"Client {client_id} registered. Its secret (shown once): {secret}")
        return
    creds = {"client_id": client_id, "client_secret": secret, "scopes": scope}
    credentials_file().write_text(json.dumps(creds, indent=2), encoding="utf-8")
    console.print(f"Client {client_id} registered with {', '.join(scope)}; HQ keeps its secret.")


@fed_app.command("idp")
def fed_idp(port: Annotated[int, typer.Option(help="Identity provider port")] = 8320) -> None:
    """Run the federation's identity provider (OAuth 2.0 token endpoint) over TLS."""
    settings = get_settings()
    registry = ClientRegistry(settings.federation_dir / "oauth" / "clients.json")
    key = agent_key(settings.federation_dir, "idp")
    console.print(f"Federation identity provider at {settings.a2a_idp_url}")
    pki = pki_dir()
    uvicorn.run(
        idp_app(registry, key, settings.a2a_idp_url.rstrip("/")),
        host=settings.a2a_host,
        port=port,
        ssl_keyfile=str(pki / "server.key"),
        ssl_certfile=str(pki / "server.crt"),
    )
