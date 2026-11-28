"""`sovereign-hq sov ...`: the sovereignty commands of Module 10."""

from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from sovereign_hq.core.settings import get_settings
from sovereign_hq.sovereign.egress import OUTSIDE_WORLD, EgressLog, KillSwitch, audit, load_policy

sov_app = typer.Typer(help="Sovereignty: borders, identity and private models (Module 10).")
egress_app = typer.Typer(help="Zero data egress: the allow-list, the log and the kill switch.")
sov_app.add_typer(egress_app, name="egress")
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
