"""`sovereign-hq hq run`: the capstone mission, start to finish."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from sovereign_hq.core.settings import get_settings
from sovereign_hq.federation.keys import agent_key
from sovereign_hq.hq.mission import FAULTS, Mission, report, run_mission
from sovereign_hq.sovereign.twin import PolicyRefused, load_signed_policy

mission_app = typer.Typer(help="The capstone: a 12-hour sovereign mission on a simulated clock.")
console = Console()


@mission_app.command("run")
def hq_run(
    fault: Annotated[list[str] | None, typer.Option(help="Inject: deadlock, overcurrent")] = None,
    policy: Annotated[bool, typer.Option(help="Use the signed policy from Lab 98")] = False,
) -> None:
    """Run SHP-1001 from Rotterdam to Dubai: attest, protect, book, cool, audit, report."""
    settings = get_settings()
    unknown = set(fault or []) - set(FAULTS)
    if unknown:
        console.print(f"Unknown fault: {', '.join(sorted(unknown))}. Choose from {FAULTS}.")
        raise typer.Exit(1)
    mission_id = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    mission = Mission(settings, Path("data/state/hq") / mission_id, set(fault or []))
    if policy:
        public = agent_key(settings.twin_dir, "fleet").public_key()
        try:
            mission.policy = load_signed_policy(settings.twin_dir / "policy.json", public)
        except (PolicyRefused, FileNotFoundError) as error:
            console.print(f"Policy refused: {error}")
            raise typer.Exit(1) from error
    success, supervisor = run_mission(mission)
    for time, stage, text in supervisor.timeline:
        console.print(f"{time}  {stage:<21} {text}", markup=False, highlight=False)
    path = Path("reports/capstone") / f"mission-{mission_id}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(report(mission, supervisor, success), encoding="utf-8")
    verdict = "MISSION COMPLETE" if success else "MISSION STOPPED"
    console.print(f"[bold]{verdict}[/] after {mission.clock.minutes} simulated minutes.")
    console.print(f"Report: {path}")
    if not success:
        raise typer.Exit(1)
