"""Caravan Logistics' company records (seed data) loaded from CSV and JSON files."""

import csv
import json
from pathlib import Path


def read_csv(path: Path) -> list[dict[str, str]]:
    """Read a CSV file into a list of rows; each row maps column name to text."""
    with path.open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


class SeedData:
    """Shipments, carriers and customs rules, indexed by their IDs."""

    def __init__(self, data_dir: Path) -> None:
        seed = data_dir / "seed"
        self.shipments = {row["shipment_id"]: row for row in read_csv(seed / "shipments.csv")}
        self.carriers = {row["carrier_id"]: row for row in read_csv(seed / "carriers.csv")}
        rules = (seed / "customs_rules.json").read_text(encoding="utf-8")
        self.customs_rules: dict[str, dict] = json.loads(rules)
