"""`sovereign-hq trust ...`: the confidential-computing commands of Module 5 (simulated)."""

import json
import tempfile
from pathlib import Path
from typing import Annotated

import httpx
import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from sovereign_hq.core.seed import SeedData
from sovereign_hq.core.settings import get_settings
from sovereign_hq.llm.client import LLM
from sovereign_hq.trust import zk
from sovereign_hq.trust.attestation import TrustPolicy, Verdict, Verifier, make_quote
from sovereign_hq.trust.bench import EchoClient, EchoServer, serve_in_thread, time_it
from sovereign_hq.trust.boot import golden_values, measured_boot
from sovereign_hq.trust.broker import EnclaveKeyClient, KeyBroker, KeyRefused
from sovereign_hq.trust.enclave import Enclave, SealError
from sovereign_hq.trust.gpu import SimulatedGPU
from sovereign_hq.trust.hardware import SimulatedCPU
from sovereign_hq.trust.partition import PartitionedInference, Redactor
from sovereign_hq.trust.service import create_app
from sovereign_hq.trust.state import RollbackError, SealedState
from sovereign_hq.trust.workload import quote_price

trust_app = typer.Typer(help="Confidential computing: enclaves, attestation and keys (simulated).")
console = Console()
WORKLOAD = Path(__file__).with_name("workload.py")


def pricing_enclave() -> Enclave:
    """The pricing enclave on this computer's simulated CPU."""
    return Enclave(SimulatedCPU(get_settings().trust_dir), "pricing", WORKLOAD)


@trust_app.command("measure")
def trust_measure() -> None:
    """Show the pricing enclave's measurement (the fingerprint of its code)."""
    enclave = pricing_enclave()
    console.print(f"Enclave [bold]{enclave.name}[/] runs {enclave.code_path.name}")
    console.print(f"Measurement: [cyan]{enclave.measurement}[/]")


@trust_app.command("seal")
def trust_seal(
    margin: Annotated[float, typer.Argument(min=0, max=1, help="The secret margin, e.g. 0.18")],
) -> None:
    """Seal the secret margin so that only the pricing enclave on this CPU can open it."""
    enclave = pricing_enclave()
    path = enclave.cpu.trust_dir / "margin.sealed"
    path.write_bytes(enclave.seal(str(margin).encode()))
    console.print(f"Sealed the margin into {path} ({path.stat().st_size} bytes).")


@trust_app.command("price")
def trust_price(
    distance_km: Annotated[float, typer.Argument(min=1, help="Road distance in km")],
    pallets: Annotated[int, typer.Argument(min=1, max=33, help="Number of pallets")],
) -> None:
    """Price a shipment inside the enclave, using the sealed margin."""
    enclave = pricing_enclave()
    path = enclave.cpu.trust_dir / "margin.sealed"
    if not path.exists():
        console.print("[red]No sealed margin yet. Run: sovereign-hq trust seal 0.18[/]")
        raise typer.Exit(code=1)
    try:
        margin = float(enclave.unseal(path.read_bytes()))
    except SealError as error:
        console.print(f"[red]{error}[/]")
        raise typer.Exit(code=1) from None
    price = quote_price(distance_km, pallets, margin)
    console.print(f"Quote for {pallets} pallet(s) over {distance_km:g} km: [green]{price} EUR[/]")


def policy_path() -> Path:
    return get_settings().trust_dir / "policy.yaml"


def show_verdict(verdict: Verdict) -> None:
    colour = "green" if verdict.ok else "red"
    console.print(f"[{colour}]{'TRUSTED' if verdict.ok else 'REJECTED'}[/]")
    for reason in verdict.reasons:
        console.print(f"- {reason}")


@trust_app.command("enroll")
def trust_enroll(
    gpu: Annotated[bool, typer.Option(help="Also trust this computer's GPU")] = False,
) -> None:
    """As the owner: trust this computer's chip and approve the current pricing code."""
    enclave = pricing_enclave()
    policy = TrustPolicy.load(policy_path())
    if gpu:
        gpu_key = SimulatedGPU(enclave.cpu.trust_dir).gpu_key()
        if gpu_key not in policy.trusted_gpus:
            policy.trusted_gpus.append(gpu_key)
        console.print(f"Trusted GPU {gpu_key[:16]}...")
    if enclave.cpu.platform_key() not in policy.trusted_platforms:
        policy.trusted_platforms.append(enclave.cpu.platform_key())
    allowed = policy.allowed_measurements.setdefault(enclave.name, [])
    if enclave.measurement not in allowed:
        allowed.append(enclave.measurement)
    policy.save(policy_path())
    console.print(f"Trusted chip {enclave.cpu.platform_key()[:16]}... and approved")
    console.print(f"'{enclave.name}' with measurement {enclave.measurement[:16]}...")
    console.print(f"Policy saved in {policy_path()}")


@trust_app.command("attest")
def trust_attest(
    replay: Annotated[bool, typer.Option(help="Also send the same quote a second time")] = False,
    gpu: Annotated[bool, typer.Option(help="Attest the CPU and the GPU together")] = False,
) -> None:
    """Challenge the pricing enclave, let the chip sign a quote, and verify it."""
    verifier = Verifier(TrustPolicy.load(policy_path()))
    nonce = verifier.challenge()
    console.print(f"Verifier challenge (nonce): {nonce}")
    enclave = pricing_enclave()
    if gpu:
        evidence = SimulatedGPU(enclave.cpu.trust_dir).evidence(nonce)
        console.print_json(evidence.model_dump_json())
        quote = make_quote(enclave, nonce, report_data=evidence.digest())
        console.print_json(quote.model_dump_json())
        show_verdict(verifier.verify_composite(quote, evidence))
        return
    quote = make_quote(enclave, nonce)
    console.print_json(quote.model_dump_json())
    show_verdict(verifier.verify(quote))
    if replay:
        console.print("Sending the very same quote again...")
        show_verdict(verifier.verify(quote))


def vault_dir() -> Path:
    """The key broker's vault. In real life it lives on the owner's server, not here."""
    return get_settings().trust_dir / "vault"


@trust_app.command("secret-put")
def trust_secret_put(
    name: Annotated[str, typer.Argument(help="Secret name, e.g. margin")],
    value: Annotated[str, typer.Argument(help="The secret value")],
    for_enclave: Annotated[str, typer.Option("--for", help="Enclave allowed")] = "pricing",
) -> None:
    """As the owner: put a secret in the key broker's vault, for one enclave only."""
    policy = TrustPolicy.load(policy_path())
    try:
        KeyBroker(Verifier(policy), vault_dir()).store(name, value.encode())
    except ValueError as error:
        console.print(f"[red]{error}[/]")
        raise typer.Exit(code=1) from None
    allowed = policy.release_rules.setdefault(name, [])
    if for_enclave not in allowed:
        allowed.append(for_enclave)
    policy.save(policy_path())
    console.print(f"Stored '{name}' in the vault. Release rule: {name} -> {', '.join(allowed)}")


@trust_app.command("fetch")
def trust_fetch(name: Annotated[str, typer.Argument(help="Secret name, e.g. margin")]) -> None:
    """Inside the pricing enclave: attest to the key broker, receive the secret, seal it here."""
    enclave = pricing_enclave()
    verifier = Verifier(TrustPolicy.load(policy_path()))
    client = EnclaveKeyClient(enclave)
    try:
        request = client.request(name, verifier.challenge())
        wrapped = KeyBroker(verifier, vault_dir()).release(request)
    except KeyRefused as refused:
        console.print("[red]The key broker refused:[/]")
        for reason in refused.reasons:
            console.print(f"- {reason}")
        raise typer.Exit(code=1) from None
    except ValueError:
        console.print("[red]Secret names use lowercase letters, digits and hyphens.[/]")
        raise typer.Exit(code=1) from None
    size = len(wrapped.ciphertext) // 2
    console.print(f"Received '{name}', wrapped for this enclave only ({size} bytes).")
    path = enclave.cpu.trust_dir / f"{name}.sealed"
    path.write_bytes(enclave.seal(client.open(wrapped)))
    console.print(f"Opened it inside the enclave and sealed it into {path}")


def zk_identity() -> tuple[int, int]:
    """The pricing agent's secret number and its public number (zk_agent.pub is the "registry")."""
    folder = get_settings().trust_dir
    folder.mkdir(parents=True, exist_ok=True)
    key, pub = folder / "zk_agent.key", folder / "zk_agent.pub"
    if not key.exists():
        secret, public = zk.keygen()
        key.write_text(f"{secret:x}", encoding="utf-8")
        pub.write_text(f"{public:x}", encoding="utf-8")
    return int(key.read_text(encoding="utf-8"), 16), int(pub.read_text(encoding="utf-8"), 16)


def proof_path() -> Path:
    return get_settings().trust_dir / "proof.json"


@trust_app.command("zk-prove")
def trust_zk_prove(
    distance_km: Annotated[float, typer.Argument(min=1, help="Road distance in km")],
    pallets: Annotated[int, typer.Argument(min=1, max=33, help="Number of pallets")],
) -> None:
    """Price a shipment in the enclave and publish the result with a zero-knowledge proof."""
    enclave = pricing_enclave()
    try:
        margin = float(enclave.unseal((enclave.cpu.trust_dir / "margin.sealed").read_bytes()))
    except (FileNotFoundError, SealError):
        console.print("[red]No usable margin. Run: sovereign-hq trust fetch margin[/]")
        raise typer.Exit(code=1) from None
    price = quote_price(distance_km, pallets, margin)
    work = f"{distance_km:g} km x {pallets} pallets = {price} EUR"
    claim = f"pricing {enclave.measurement[:16]}: {work}"
    secret, public = zk_identity()
    record = {"statement": claim, "proof": zk.prove(secret, public, claim).model_dump()}
    proof_path().write_text(json.dumps(record, indent=2), encoding="utf-8")
    console.print(f"Claim: {claim}")
    console.print(f"Proof saved in {proof_path()}")
    console.print(f"Agent's public number (registered): {f'{public:x}'[:16]}...")


@trust_app.command("zk-verify")
def trust_zk_verify() -> None:
    """As anyone: check the published claim against the agent's registered public number."""
    _, public = zk_identity()
    record = json.loads(proof_path().read_text(encoding="utf-8"))
    proof = zk.Proof.model_validate(record["proof"])
    if zk.verify(public, record["statement"], proof):
        console.print(f"[green]VALID[/]: the pricing agent vouches for: {record['statement']}")
    else:
        console.print("[red]INVALID[/]: this proof does not match the claim and the agent's key")


def discount_state() -> SealedState:
    """The pricing agent's discount budget: sealed, and versioned by the chip's counter."""
    enclave = pricing_enclave()
    return SealedState(enclave, "discount", enclave.cpu.trust_dir / "discount.sealed")


@trust_app.command("budget-init")
def trust_budget_init(
    euros: Annotated[int, typer.Argument(min=1, max=100_000, help="Discount budget in EUR")],
) -> None:
    """Give the pricing agent a discount budget, kept as sealed, versioned state."""
    version = discount_state().save({"left": euros})
    console.print(f"Discount budget set to {euros} EUR (version {version}).")


@trust_app.command("discount")
def trust_discount(
    euros: Annotated[int, typer.Argument(min=1, help="Discount to grant in EUR")],
) -> None:
    """Grant a discount from the budget: load, check, subtract, save."""
    state = discount_state()
    try:
        left = state.load()["left"]
    except FileNotFoundError:
        console.print("[red]No budget yet. Run: sovereign-hq trust budget-init 500[/]")
        raise typer.Exit(code=1) from None
    except (RollbackError, SealError) as error:
        console.print(f"[red]{error}[/]")
        raise typer.Exit(code=1) from None
    if euros > left:
        console.print(f"[red]Refused: only {left} EUR left.[/]")
        raise typer.Exit(code=1)
    version = state.save({"left": left - euros})
    console.print(f"Granted {euros} EUR. {left - euros} EUR left (version {version}).")


@trust_app.command("ask-private")
def trust_ask_private(
    request: Annotated[str, typer.Argument(help="A request that contains private details")],
) -> None:
    """Draft a customer email: private details stay in the enclave, the model sees placeholders."""
    settings = get_settings()
    customers = sorted({row["customer"] for row in SeedData(settings.data_dir).shipments.values()})
    result = PartitionedInference(LLM(settings), Redactor(customers)).ask(request)
    console.print(Panel(Text(result.crossed[0]), title="Sent to the model (outside the enclave)"))
    console.print(Panel(Text(result.crossed[1]), title="The model's reply (outside the enclave)"))
    title = f"Final email (inside the enclave, {result.private_items} private details put back)"
    console.print(Panel(Text(result.answer), title=title))


@trust_app.command("boot-golden")
def trust_boot_golden() -> None:
    """As the owner, on a trusted build machine: record the approved measurement of every stage."""
    path = Path("infra/trust/golden.json")
    golden = golden_values()
    path.write_text(json.dumps(golden, indent=2) + "\n", encoding="utf-8")
    console.print(f"Wrote the golden values of {len(golden)} boot stages to {path}")


@trust_app.command("boot")
def trust_boot() -> None:
    """Simulate a measured boot of this machine and write the signed boot log."""
    cpu = SimulatedCPU(get_settings().trust_dir)
    log = measured_boot(cpu)
    path = cpu.trust_dir / "boot_log.json"
    path.write_text(log.model_dump_json(indent=2), encoding="utf-8")
    for event in log.events:
        console.print(f"- {event.stage:<10} {event.component:<15} {event.digest[:16]}...")
    console.print(f"Final PCR (signed by the chip): {log.pcr[:16]}... saved in {path}")


@trust_app.command("bench")
def trust_bench(
    runs: Annotated[int, typer.Option(min=20, max=5000, help="Timed runs per operation")] = 200,
    port: Annotated[int, typer.Option(min=1024, max=65535, help="Port for the HTTP test")] = 8210,
) -> None:
    """Measure the latency of each security step and each boundary crossing."""
    enclave = pricing_enclave()
    policy = TrustPolicy.load(policy_path())
    verifier = Verifier(policy)
    timings = [
        time_it("seal + unseal (in process)", lambda: enclave.unseal(enclave.seal(b"0.18")), runs),
        time_it(
            "quote + verify (in process)",
            lambda: verifier.verify(make_quote(enclave, verifier.challenge())),
            runs,
        ),
    ]
    with tempfile.TemporaryDirectory() as vault:
        rules = {**policy.release_rules, "bench": ["pricing"]}
        bench_policy = policy.model_copy(update={"release_rules": rules})
        broker = KeyBroker(Verifier(bench_policy), Path(vault))
        broker.store("bench", b"0.18")

        def key_release() -> None:
            client = EnclaveKeyClient(enclave)
            client.open(broker.release(client.request("bench", broker.verifier.challenge())))

        timings.append(time_it("key release (in process)", key_release, runs))
    with EchoServer() as server:
        echo = EchoClient(server.port)
        payload = b"x" * 1024

        def tcp_round_trip() -> None:
            echo.round_trip(payload)

        timings.append(time_it("TCP round trip, 1 KB (loopback)", tcp_round_trip, runs))
        echo.close()
    try:
        with serve_in_thread(create_app(policy), port) as url, httpx.Client(base_url=url) as http:

            def attest_over_http() -> None:
                nonce = http.post("/challenge").json()["nonce"]
                quote = make_quote(enclave, nonce).model_dump()
                http.post("/attest", json=quote).raise_for_status()

            timings.append(time_it("challenge + attest (HTTP loopback)", attest_over_http, runs))
    except RuntimeError as error:
        console.print(f"[red]{error} Try another port with --port.[/]")
        raise typer.Exit(code=1) from None
    table = Table(title=f"Latency per operation ({runs} runs each, in milliseconds)")
    for column in ("Operation", "p50", "p95", "p99"):
        table.add_column(column, justify="left" if column == "Operation" else "right")
    for timing in sorted(timings, key=lambda item: item.p50):
        table.add_row(timing.name, f"{timing.p50:.3f}", f"{timing.p95:.3f}", f"{timing.p99:.3f}")
    console.print(table)
