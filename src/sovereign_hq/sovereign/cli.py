"""`sovereign-hq sov ...`: the sovereignty commands of Module 10."""

import asyncio
import json
import time
from datetime import date
from pathlib import Path
from typing import Annotated

import httpx
import numpy as np
import typer
import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from ollama import Client
from pydantic import ValidationError
from rich.console import Console
from rich.table import Table

from sovereign_hq.core.seed import SeedData
from sovereign_hq.core.settings import get_settings
from sovereign_hq.federation.connect import make_client
from sovereign_hq.federation.keys import agent_key
from sovereign_hq.llm.client import LLM
from sovereign_hq.sovereign.brand import (
    BrandError,
    BrandGuardrail,
    brand_manifest,
    did_document,
    did_url,
    did_web,
    load_yaml,
    sign_charter,
    trust_graph,
    verify_charter,
)
from sovereign_hq.sovereign.egress import OUTSIDE_WORLD, EgressLog, KillSwitch, audit, load_policy
from sovereign_hq.sovereign.guardrails import AuditLog, CeaseOrder, load_events, load_manifest
from sovereign_hq.sovereign.guardrails import audit as audit_activity
from sovereign_hq.sovereign.hybrid import CloudModel, HybridRouter, classify
from sovereign_hq.sovereign.identity import (
    IdentityError,
    MandateGate,
    SecureElement,
    issue_credential,
    new_request,
    present,
    read_disclosure,
    split,
    verify_presentation,
    wallet_key,
)
from sovereign_hq.sovereign.iot import run_agent, run_truck
from sovereign_hq.sovereign.models import describe, hardening_problems, pin, verify
from sovereign_hq.sovereign.physical import decide
from sovereign_hq.sovereign.residency import (
    RegionalKeyVault,
    ResidencyPolicy,
    ResidencyViolation,
    admit,
    border_check,
    load_residency,
    save_sealed,
)
from sovereign_hq.sovereign.twin import (
    GateRules,
    PolicyRefused,
    evaluate,
    load_signed_policy,
    q_policy,
    rule_policy,
    save_policy,
    sign_policy,
    train,
    transfer_gate,
)

sov_app = typer.Typer(help="Sovereignty: borders, identity and private models (Module 10).")
egress_app = typer.Typer(help="Zero data egress: the allow-list, the log and the kill switch.")
sov_app.add_typer(egress_app, name="egress")
residency_app = typer.Typer(help="Territorial residency: regions, envelopes and regional keys.")
sov_app.add_typer(residency_app, name="residency")
id_app = typer.Typer(help="The agent's digital twin identity: an SD-JWT credential.")
sov_app.add_typer(id_app, name="id")
model_app = typer.Typer(help="The private inference engine: pinned weights and hardening.")
sov_app.add_typer(model_app, name="model")
brand_app = typer.Typer(help="Entity verification: JSON-LD brand, did:web, trust graph, charter.")
sov_app.add_typer(brand_app, name="brand")
hybrid_app = typer.Typer(help="Hybrid models: sovereign requests local, public ones to the cloud.")
sov_app.add_typer(hybrid_app, name="hybrid")
iot_app = typer.Typer(help="Physical AI: reefer sensors and actuators over MQTT.")
sov_app.add_typer(iot_app, name="iot")
twin_app = typer.Typer(help="Sim-to-real: train in the digital twin, gate, sign.")
sov_app.add_typer(twin_app, name="twin")
guard_app = typer.Typer(help="Guardrails: hard limits, signed audit log, cease and desist.")
sov_app.add_typer(guard_app, name="guard")
console = Console()


def kill_switch() -> KillSwitch:
    return KillSwitch(get_settings().sovereign_dir / "killswitch.json")


@egress_app.command("check")
def egress_check(urls: Annotated[list[str], typer.Argument(help="Addresses to check")]) -> None:
    """Say, without sending anything, whether the policy lets each address through."""
    policy = load_policy(get_settings().egress_policy_file)
    for url in urls:
        verdict = "[green]allowed[/]" if policy.allows(url) else "[red]blocked[/]"
        console.print(f"{verdict}  {url}")


@egress_app.command("log")
def egress_log(last: Annotated[int, typer.Option(min=1)] = 10) -> None:
    """Show the most recent outgoing attempts the guard has seen."""
    entries = EgressLog(get_settings().egress_log).entries()[-last:]
    table = Table(title="Outgoing attempts (newest last)")
    for column in ("At (UTC)", "Host", "Allowed"):
        table.add_column(column)
    for entry in entries:
        allowed = "[green]yes[/]" if entry["allowed"] else "[red]no[/]"
        table.add_row(entry["at"], entry["host"], allowed)
    console.print(table)


@egress_app.command("audit")
def egress_audit(
    urls: Annotated[list[str] | None, typer.Option("--url", help="Outside addresses")] = None,
) -> None:
    """Try to reach the outside world. If anything answers, pull the kill switch."""
    switch = kill_switch()
    results = audit(switch, urls or OUTSIDE_WORLD)
    for url, reached in results.items():
        console.print(f"{'[red]ESCAPED[/]' if reached else '[green]sealed [/]'}  {url}")
    state = switch.engaged()
    if state:
        console.print(f"[bold red]Kill switch ON[/]: {state['reason']}. All agent traffic stops.")
        raise typer.Exit(1)
    console.print("[bold green]Sealed:[/] nothing left the building.")


@egress_app.command("status")
def egress_status() -> None:
    """Is the kill switch on?"""
    state = kill_switch().engaged()
    if state:
        console.print(f"[bold red]Kill switch ON[/] since {state['engaged_at']}: {state['reason']}")
    else:
        console.print("[green]Kill switch off[/]: allowed traffic flows.")


@egress_app.command("release")
def egress_release() -> None:
    """Turn the kill switch off again (a person decides, never the agents)."""
    if kill_switch().release():
        console.print("Kill switch released. Allowed traffic flows again.")
    else:
        console.print("The kill switch was already off.")


def residency_policy() -> ResidencyPolicy:
    return load_residency(get_settings().residency_file)


@residency_app.command("show")
def residency_show() -> None:
    """List the regions we know and whether they are inside our territory."""
    policy = residency_policy()
    table = Table(title=f"Regions (territory {policy.territory}, home {policy.home_region})")
    for column in ("Region", "City", "Country", "Inside?"):
        table.add_column(column)
    for name, region in policy.regions.items():
        inside = "[green]yes[/]" if policy.inside(name) else "[red]no[/]"
        table.add_row(name, region.city, region.country, inside)
    console.print(table)


@residency_app.command("lock")
def residency_lock(
    resource: Annotated[str, typer.Argument(help="What to create, e.g. archive-bucket")],
    region: Annotated[str, typer.Option(help="Where to create it")],
) -> None:
    """Ask the region lock whether a resource may be created in a region."""
    try:
        residency_policy().region_lock(resource, region)
    except ResidencyViolation as error:
        console.print(f"[red]Refused:[/] {error}")
        raise typer.Exit(1) from error
    console.print(f"[green]Allowed:[/] {resource} may be created in {region}.")


@residency_app.command("admit")
def residency_admit(
    sender: Annotated[str, typer.Option(help="The agent that sends the data")],
    origin_region: Annotated[str, typer.Option(help="Where that agent runs")],
    data_class: Annotated[str, typer.Option(help="personal, operational or public")],
) -> None:
    """Run an incoming envelope through the residency-aware check."""
    data = {
        "sender": sender,
        "origin_region": origin_region,
        "data_class": data_class,
        "body": {},
    }
    try:
        envelope = admit(residency_policy(), data)
    except ValidationError as error:
        console.print(f"[red]Refused before processing:[/] {error.errors()[0]['msg']}")
        raise typer.Exit(1) from error
    except ResidencyViolation as error:
        console.print(f"[red]Refused before processing:[/] {error}")
        raise typer.Exit(1) from error
    console.print(f"[green]Admitted:[/] {envelope.data_class} data from {envelope.sender}.")


@residency_app.command("seal")
def residency_seal(
    name: Annotated[str, typer.Argument(help="A name for the sealed record")],
    text: Annotated[str, typer.Argument(help="The personal data to protect")],
    region: Annotated[str, typer.Option(help="The region whose key seals it")],
) -> None:
    """Encrypt data with the regional key of one region."""
    policy = residency_policy()
    try:
        policy.region_lock("a personal-data key", region)
    except ResidencyViolation as error:
        console.print(f"[red]Refused:[/] {error}")
        raise typer.Exit(1) from error
    settings = get_settings()
    sealed = RegionalKeyVault(settings.sovereign_dir / "keys", region).seal("personal", text)
    path = settings.sovereign_dir / "sealed" / f"{name}.json"
    save_sealed(path, sealed)
    console.print(f"Sealed in {region} with its own key: {path}")


@residency_app.command("open")
def residency_open(
    name: Annotated[str, typer.Argument(help="The sealed record")],
    region: Annotated[str, typer.Option(help="The region trying to open it")],
) -> None:
    """Decrypt a sealed record, only in the region that sealed it."""
    settings = get_settings()
    sealed = json.loads((settings.sovereign_dir / "sealed" / f"{name}.json").read_text("utf-8"))
    try:
        text = RegionalKeyVault(settings.sovereign_dir / "keys", region).open(sealed)
    except ResidencyViolation as error:
        console.print(f"[red]Refused:[/] {error}")
        raise typer.Exit(1) from error
    console.print(f"[green]Opened in {region}:[/] {text}")


async def measure_rtt(url: str, tries: int = 5) -> float:
    """The fastest of a few round trips, in milliseconds, over one open connection."""
    times = []
    async with make_client(url, 10) as http:
        for _ in range(tries + 1):
            start = time.perf_counter()
            await http.get(f"{url}/.well-known/agent-card.json")
            times.append((time.perf_counter() - start) * 1000)
    return min(times[1:])  # the first one also opened the connection


@sov_app.command("border")
def sov_border(
    url: Annotated[str, typer.Argument(help="The partner agent to check")],
    claimed_region: Annotated[str, typer.Option(help="Where the partner says it runs")],
    rtt_ms: Annotated[float | None, typer.Option(help="Use this round trip instead")] = None,
) -> None:
    """The latency border guard: can the partner really be where it says?"""
    measured = rtt_ms if rtt_ms is not None else asyncio.run(measure_rtt(url))
    result = border_check(residency_policy(), measured, claimed_region)
    console.print(
        f"Round trip {result.rtt_ms:.2f} ms: the partner is at most {result.radius_km} km away."
    )
    console.print(
        f"It claims {result.claimed_region}, {result.claimed_km} km away. "
        f"Nearest foreign region: {result.nearest_foreign_km} km."
    )
    colours = {"impossible": "red", "inside": "green", "unproven": "yellow"}
    console.print(f"Verdict: [bold {colours[result.verdict]}]{result.verdict}[/]")


PERSON = "agents/identity/layla-haddad.yaml"


def identity_paths() -> tuple[Path, Path, Path]:
    folder = get_settings().sovereign_dir / "identity"
    return (
        folder / "issuer.jwk.json",
        folder / "secure-element" / "caravan-hq.jwk.json",
        folder / "agent-twin.sd-jwt",
    )


def load_credential() -> str:
    path = identity_paths()[2]
    if not path.exists():
        console.print("No credential yet. Run: uv run sovereign-hq sov id issue")
        raise typer.Exit(1)
    return path.read_text(encoding="utf-8")


@id_app.command("issue")
def id_issue() -> None:
    """The wallet issuer signs a twin credential for our agent (selective claims hidden)."""
    person = yaml.safe_load(Path(PERSON).read_text(encoding="utf-8"))
    issuer_path, element_path, credential_path = identity_paths()
    element = SecureElement(element_path)
    credential = issue_credential(
        wallet_key(issuer_path),
        person["issuer"],
        element.public_jwk(),
        person["visible"],
        person["selective"],
    )
    credential_path.write_text(credential, encoding="utf-8")
    hidden = len(split(credential)[1])
    console.print(f"Issued {credential_path}: {len(credential)} characters, {hidden} hidden claims")


@id_app.command("show")
def id_show() -> None:
    """The holder's own view: every hidden claim it could disclose."""
    table = Table(title="Agent twin credential (holder's view)")
    for column in ("Claim", "Value"):
        table.add_column(column)
    for disclosure in split(load_credential())[1]:
        name, value = read_disclosure(disclosure)
        table.add_row(name, json.dumps(value))
    console.print(table)


def prove(claims: list[str], verifier: str, purpose: str) -> dict:
    """One OpenID4VP-style round: the verifier asks, the agent presents, the verifier checks."""
    issuer_path, element_path, _ = identity_paths()
    request = new_request(verifier, claims, purpose)
    presentation = present(load_credential(), request, SecureElement(element_path))
    return verify_presentation(presentation, wallet_key(issuer_path), request)


@id_app.command("prove")
def id_prove(
    claim: Annotated[list[str], typer.Option(help="A claim the verifier asks for")],
    verifier: Annotated[str, typer.Option(help="Who asks")] = "gulf-reefer",
) -> None:
    """Show a verifier only the claims it asks for, bound to its fresh nonce."""
    try:
        seen = prove(claim, verifier, "check who this agent acts for")
    except IdentityError as error:
        console.print(f"[red]Not accepted:[/] {error}")
        raise typer.Exit(1) from error
    console.print(f"[green]{verifier} accepted the presentation.[/] It sees:")
    console.print_json(data=seen)


@id_app.command("act")
def id_act(
    action: Annotated[str, typer.Argument(help="e.g. book_carrier")],
    amount: Annotated[float, typer.Option(min=0, help="Value in EUR")] = 0.0,
) -> None:
    """The mandate gate: may the agent do this, for this amount, on its human's behalf?"""
    try:
        seen = prove(["role", "mandate"], "caravan-hq-gate", f"authorize {action}")
    except IdentityError as error:
        console.print(f"[red]Refused:[/] {error}")
        raise typer.Exit(1) from error
    reason = MandateGate(seen["mandate"]).check(action, amount, date.today())
    if reason:
        console.print(f"[red]Refused:[/] {reason}")
        raise typer.Exit(1)
    console.print(f"[green]Allowed:[/] {action} for {amount:.2f} EUR, within the mandate.")


def model_server() -> Client:
    return Client(host=str(get_settings().ollama_host))


@model_app.command("inspect")
def model_inspect() -> None:
    """Show how the chat and embedding models are stored: format, size and quantization."""
    settings = get_settings()
    table = Table(title="Local model weights")
    for column in ("Model", "Format", "Parameters", "Quantization", "Size", "Bits per weight"):
        table.add_column(column)
    for name in (settings.chat_model, settings.embed_model):
        model = describe(model_server(), name)
        bits = model.bits_per_weight()
        table.add_row(
            name,
            model.format,
            model.parameter_size,
            model.quantization_level,
            f"{model.size / 1e9:.2f} GB",
            f"{bits:.1f}" if bits else "?",
        )
    console.print(table)


@model_app.command("pin")
def model_pin() -> None:
    """Record the digest of every model the agents use, like a lock file for weights."""
    settings = get_settings()
    names = [settings.chat_model, settings.embed_model]
    pinned = pin(model_server(), names, settings.models_lock_file)
    for model in pinned:
        console.print(f"Pinned {model.name} at {model.digest[:12]}")
    console.print(f"Saved {settings.models_lock_file}")


@model_app.command("verify")
def model_verify() -> None:
    """Check the weights on the model server still match the pins."""
    problems = verify(model_server(), get_settings().models_lock_file)
    for problem in problems:
        console.print(f"[red]Mismatch:[/] {problem}")
    if problems:
        raise typer.Exit(1)
    console.print("[green]Every model matches its pinned digest.[/]")


@model_app.command("harden")
def model_harden(
    service: Annotated[str, typer.Argument(help="The Compose service to check")] = "ollama-private",
) -> None:
    """Check a model server in compose.yaml is sealed off and configured for many agents."""
    compose = yaml.safe_load(Path("compose.yaml").read_text(encoding="utf-8"))
    problems = hardening_problems(compose, service)
    for problem in problems:
        console.print(f"[red]Not hardened:[/] {problem}")
    if problems:
        raise typer.Exit(1)
    console.print(f"[green]{service} is sealed:[/] internal networks only, no published ports.")


def charter_file() -> Path:
    return get_settings().sovereign_dir / "brand" / "charter.jwt"


@brand_app.command("manifest")
def brand_show_manifest() -> None:
    """Print the JSON-LD brand manifest (what HQ serves at /brand.jsonld)."""
    settings = get_settings()
    brand = load_yaml(settings.brand_dir / "brand.yaml")
    console.print_json(data=brand_manifest(brand, did_web(settings.a2a_public_url)))


@brand_app.command("did")
def brand_did() -> None:
    """Print HQ's did:web document (what HQ serves at /.well-known/did.json)."""
    settings = get_settings()
    brand = load_yaml(settings.brand_dir / "brand.yaml")
    key = agent_key(settings.federation_dir, "hq")
    did = did_web(settings.a2a_public_url)
    document = did_document(did, key.public_key(), settings.a2a_public_url, brand["website"])
    console.print_json(data=document)


@brand_app.command("trust")
def brand_trust() -> None:
    """Score the sameAs trust graph: which profiles really point back to us?"""
    settings = get_settings()
    brand = load_yaml(settings.brand_dir / "brand.yaml")
    score, rows = trust_graph(brand, load_yaml(settings.brand_dir / "profiles.yaml"))
    table = Table(title="sameAs trust graph")
    for column in ("Profile", "Kind", "Links back?"):
        table.add_column(column)
    for url, kind, confirmed in rows:
        table.add_row(url, kind, "[green]yes[/]" if confirmed else "[red]no[/]")
    console.print(table)
    console.print(f"Entity score: [bold]{score:.2f}[/] (confirmed weight / claimed weight)")


@brand_app.command("sign")
def brand_sign() -> None:
    """Sign the mission charter with HQ's key, the one named in the DID document."""
    settings = get_settings()
    brand = load_yaml(settings.brand_dir / "brand.yaml")
    key = agent_key(settings.federation_dir, "hq")
    token = sign_charter(brand, key, did_web(settings.a2a_public_url))
    charter_file().parent.mkdir(parents=True, exist_ok=True)
    charter_file().write_text(token, encoding="utf-8")
    console.print(f"Signed the charter: {charter_file()}")


async def fetch_did_document(did: str) -> dict:
    url = did_url(did)
    async with make_client(url, 10) as http:
        response = await http.get(url)
        response.raise_for_status()
        return response.json()


@brand_app.command("check")
def brand_check(
    instruction: Annotated[str, typer.Argument(help="An instruction given to the agent")],
) -> None:
    """The brand guardrail: resolve HQ's DID, verify the charter, then judge the instruction."""
    did = did_web(get_settings().a2a_public_url)
    try:
        token = charter_file().read_text(encoding="utf-8")
        charter = verify_charter(token, asyncio.run(fetch_did_document(did)))
    except (BrandError, FileNotFoundError, httpx.HTTPError) as error:
        console.print(f"[red]No trusted charter:[/] {error}")
        raise typer.Exit(1) from error
    accepted, reason = BrandGuardrail(charter).check(instruction)
    console.print(f"Charter verified through {did}")
    console.print(f"[{'green' if accepted else 'red'}]{reason}[/]")
    if not accepted:
        raise typer.Exit(1)


def customers() -> list[str]:
    shipments = SeedData(get_settings().data_dir).shipments
    return sorted({shipment["customer"] for shipment in shipments.values()})


@hybrid_app.command("classify")
def hybrid_classify(prompt: Annotated[str, typer.Argument(help="A request for a model")]) -> None:
    """The pre-flight check alone: PUBLIC or SOVEREIGN, and why."""
    result = classify(prompt, customers())
    colour = "green" if result.label == "PUBLIC" else "yellow"
    console.print(f"[bold {colour}]{result.label}[/] {', '.join(result.reasons)}")


@hybrid_app.command("ask")
def hybrid_ask(
    prompt: Annotated[str, typer.Argument(help="A request for a model")],
    sanitize: Annotated[bool, typer.Option(help="Scrub identifiers before using the cloud")] = True,
) -> None:
    """Route one request: classify, scrub if needed, send it to the right model."""
    settings = get_settings()
    cloud = CloudModel(
        settings.cloud_base_url,
        settings.cloud_api_key.get_secret_value(),
        settings.cloud_model,
        load_policy(settings.egress_policy_file),
        EgressLog(settings.egress_log),
        kill_switch(),
    )
    local = LLM(settings)
    router = HybridRouter(
        customers(),
        local=lambda text: local.chat([{"role": "user", "content": text}]).text,
        cloud=cloud.ask,
    )
    try:
        routed = router.route(prompt, sanitize=sanitize)
    except PermissionError as error:
        console.print(f"[red]Not sent:[/] {error}")
        raise typer.Exit(1) from error
    reasons = ", ".join(routed.reasons)
    console.print(f"[bold]{routed.label}[/] -> [bold]{routed.target}[/] {reasons}")
    console.print(f"[dim]Sent:[/] {routed.sent}")
    console.print(routed.answer)


@iot_app.command("truck")
def iot_truck(
    unit: Annotated[str, typer.Argument(help="The reefer unit, e.g. RF-07")] = "RF-07",
    minutes: Annotated[int, typer.Option(min=1, help="Simulated minutes to run")] = 60,
    tick: Annotated[float, typer.Option(min=0.05, help="Real seconds per minute")] = 0.5,
    fault_at: Annotated[int | None, typer.Option(help="Minute a compressor fault starts")] = None,
) -> None:
    """Run the simulated reefer and its edge controller (sensors, interlock, actuator)."""
    settings = get_settings()
    console.print(f"Truck {unit}: {minutes} simulated minutes, broker {settings.mqtt_host}")
    run_truck(unit, settings.mqtt_host, settings.mqtt_port, minutes, tick, fault_at, console.print)


@iot_app.command("agent")
def iot_agent(
    unit: Annotated[str, typer.Argument(help="The reefer unit")] = "RF-07",
    policy: Annotated[bool, typer.Option(help="Use the signed, trained policy (Lab 98)")] = False,
) -> None:
    """Run the reefer agent: read telemetry, keep 2–8 °C, send compressor commands."""
    settings = get_settings()
    choose = decide
    if policy:
        public = agent_key(settings.twin_dir, "fleet").public_key()
        try:
            choose = load_signed_policy(settings.twin_dir / "policy.json", public)
        except (PolicyRefused, FileNotFoundError) as error:
            console.print(f"[red]Policy refused:[/] {error}")
            raise typer.Exit(1) from error
        console.print("Loaded the signed policy from the digital twin.")
    console.print(f"Reefer agent for {unit} listening on {settings.mqtt_host}:{settings.mqtt_port}")
    run_agent(unit, settings.mqtt_host, settings.mqtt_port, console.print, policy=choose)


@twin_app.command("train")
def twin_train(
    episodes: Annotated[int, typer.Option(min=100, help="Practice runs in the twin")] = 2000,
    seed: Annotated[int, typer.Option(help="Makes the training repeatable")] = 7,
) -> None:
    """Train a cooling policy with Q-learning in randomized digital twins."""
    started = time.perf_counter()
    q = train(episodes, seed)
    path = get_settings().twin_dir / "policy.json"
    digest = save_policy(path, q, {"episodes": episodes, "seed": seed, "algorithm": "q-learning"})
    path.with_suffix(".sig").unlink(missing_ok=True)  # a new policy must pass the gate again
    took = time.perf_counter() - started
    console.print(f"Trained {episodes} episodes in {took:.0f} s. Weights {digest[:16]} in {path}")


@twin_app.command("gate")
def twin_gate(episodes: Annotated[int, typer.Option(min=10)] = 50) -> None:
    """The transfer gate: test the policy in unseen twins; sign it only if it passes."""
    settings = get_settings()
    path = settings.twin_dir / "policy.json"
    q = np.array(json.loads(path.read_text(encoding="utf-8"))["q"])
    trained = evaluate(q_policy(q), episodes, seed=10_000)
    baseline = evaluate(rule_policy, episodes, seed=10_000)
    table = Table(title=f"Transfer gate ({episodes} unseen randomized twins)")
    for column in ("Policy", "In 2-8 °C", "Worst run", "Switches per hour"):
        table.add_column(column)
    for name, scores in (("trained (Q-learning)", trained), ("hand-written rule", baseline)):
        table.add_row(
            name,
            f"{scores.in_band:.1%}",
            f"{scores.worst:.1%}",
            f"{scores.switches_per_hour:.1f}",
        )
    console.print(table)
    problems = transfer_gate(trained, baseline, GateRules())
    for problem in problems:
        console.print(f"[red]Gate:[/] {problem}")
    if problems:
        raise typer.Exit(1)
    signature = sign_policy(path, agent_key(settings.twin_dir, "fleet"))
    console.print(f"[green]Passed.[/] Signed for the fleet: {signature}")


def audit_log() -> AuditLog:
    return AuditLog(get_settings().sovereign_dir / "audit" / "audit.jsonl")


def auditor_key() -> Ed25519PrivateKey:
    return agent_key(get_settings().sovereign_dir / "audit", "auditor")


def cease_order() -> CeaseOrder:
    return CeaseOrder(get_settings().sovereign_dir / "cease.json", kill_switch())


@guard_app.command("audit")
def guard_audit(
    events_file: Annotated[Path, typer.Argument(help="What the agents did")] = Path(
        "data/seed/audit_day.yaml"
    ),
) -> None:
    """Check a day of activity against the compliance manifest; log and act on every finding."""
    manifest = load_manifest(get_settings().compliance_file)
    findings = audit_activity(load_events(events_file), manifest)
    log, key = audit_log(), auditor_key()
    table = Table(title=f"Compliance audit of {events_file.name}")
    for column in ("Rule", "Finding", "Action"):
        table.add_column(column)
    for finding in findings:
        action = "CEASE AND DESIST" if finding.redline else "flagged for the board"
        log.append(finding.rule, finding.detail, action, key)
        table.add_row(finding.rule, finding.detail, action)
    console.print(table if findings else "[green]No findings: every hard limit held.[/]")
    redlines = [finding for finding in findings if finding.redline]
    if redlines:
        cease_order().issue(redlines[0].detail)
        console.print(f"[bold red]Cease and desist issued:[/] {redlines[0].detail}")
        raise typer.Exit(1)


@guard_app.command("log")
def guard_log() -> None:
    """Show the signed audit log and check that its history is untouched."""
    table = Table(title="Guardrail audit log")
    for column in ("#", "Rule", "Detail", "Action", "Hash"):
        table.add_column(column)
    for entry in audit_log().entries():
        table.add_row(
            str(entry["seq"]), entry["rule"], entry["detail"], entry["action"], entry["hash"][:12]
        )
    console.print(table)
    problems = audit_log().verify(auditor_key().public_key())
    for problem in problems:
        console.print(f"[red]Tampered:[/] {problem}")
    if problems:
        raise typer.Exit(1)
    console.print("[green]Chain and signatures verified.[/]")


@guard_app.command("status")
def guard_status() -> None:
    """Is a cease-and-desist order in force?"""
    order = cease_order().active()
    if order:
        console.print(f"[bold red]Ceased[/] since {order['issued_at']}: {order['reason']}")
    else:
        console.print("[green]Running:[/] no cease-and-desist order.")


@guard_app.command("lift")
def guard_lift(by: Annotated[str, typer.Option(help="The person lifting the order")]) -> None:
    """Lift the cease-and-desist order (a person decides, and it is logged)."""
    if not cease_order().lift():
        console.print("There is no order to lift.")
        return
    audit_log().append("cease_lifted", f"lifted by {by}", "headquarters resumed", auditor_key())
    console.print(f"Order lifted by {by}. Traffic flows again; the lift is in the audit log.")
