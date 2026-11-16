"""Ask the same question several times per sampling profile and count the different answers.

Run it from the project folder:  uv run python scripts/reproducibility.py --runs 5
"""

import argparse
import json
from datetime import datetime
from pathlib import Path

from rich.console import Console
from rich.table import Table

from sovereign_hq.core.seed import SeedData
from sovereign_hq.core.settings import get_settings
from sovereign_hq.llm.client import LLM
from sovereign_hq.llm.sampling import PRESETS, SamplingProfile

PROMPT = (
    "Write one sentence for the customer about the status of this shipment. "
    "Use only the facts in the record.\nRecord: {record}"
)


def run_profile(llm: LLM, record: dict[str, str], runs: int) -> list[str]:
    """Ask the same question `runs` times and return every answer."""
    messages = [{"role": "user", "content": PROMPT.format(record=json.dumps(record))}]
    return [llm.chat(messages).text.strip() for _ in range(runs)]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=5, help="answers per profile")
    parser.add_argument("--shipment", default="SHP-1001", help="shipment ID to describe")
    args = parser.parse_args()

    settings = get_settings()
    record = SeedData(settings.data_dir).shipments[args.shipment]
    profiles: dict[str, SamplingProfile] = {
        **PRESETS,
        "creative + seed 7": PRESETS["creative"].model_copy(update={"seed": 7}),
    }

    console = Console()
    table = Table(title=f"Reproducibility: {args.runs} runs per profile, shipment {args.shipment}")
    for column in ("Profile", "temperature", "top_p", "seed", "different answers"):
        table.add_column(column)
    lines = [f"# Reproducibility report ({datetime.now():%Y-%m-%d %H:%M})", ""]

    for name, sampling in profiles.items():
        console.print(f"Running profile [bold]{name}[/] ...")
        answers = run_profile(LLM(settings, sampling=sampling), record, args.runs)
        distinct = sorted(set(answers))
        seed = "none" if sampling.seed is None else str(sampling.seed)
        table.add_row(
            name,
            str(sampling.temperature),
            str(sampling.top_p),
            seed,
            f"{len(distinct)} of {args.runs}",
        )
        lines += [
            f"## {name} (temperature {sampling.temperature}, top_p {sampling.top_p}, seed {seed})",
            "",
        ]
        lines += [f"- ({answers.count(text)}x) {text}" for text in distinct] + [""]

    console.print(table)
    report = Path("reports") / "reproducibility.md"
    report.parent.mkdir(exist_ok=True)
    report.write_text("\n".join(lines), encoding="utf-8")
    console.print(f"Report written to {report}")


if __name__ == "__main__":
    main()
