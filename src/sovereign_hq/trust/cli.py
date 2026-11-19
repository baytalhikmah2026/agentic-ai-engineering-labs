"""`sovereign-hq trust ...`: the confidential-computing commands of Module 5 (simulated)."""

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from sovereign_hq.core.settings import get_settings
from sovereign_hq.trust.enclave import Enclave, SealError
from sovereign_hq.trust.hardware import SimulatedCPU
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
