"""A self-healing ingestion pipeline for partner rate sheets.

Partners send rate sheets in every shape: commas, semicolons, tabs or pipes (whatever the file
extension says), their own column names, and numbers like "0,42 €". The pipeline works out the
separator, maps the columns to our target schema (rules first, the model for the rest), cleans
every value, and puts rows it can't trust into quarantine instead of crashing.
"""

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import datetime
from difflib import get_close_matches
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from sovereign_hq.llm.structured import generate_structured

TARGET = ("carrier_id", "rate_eur_per_kg", "valid_from")
ALIASES = {
    "carrier_id": ["carrier", "carrier_code", "carrier_no", "carrier_id"],
    "rate_eur_per_kg": ["rate", "eur_kg", "eur_per_kg", "price_per_kg", "rate_eur_per_kg"],
    "valid_from": ["start", "from", "valid_from", "effective_date", "start_date"],
}
DELIMITERS = (",", ";", "\t", "|")
DATE_FORMATS = ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y")
CARRIER = re.compile(r"^CAR-\d{2}$")
MAPPER_SYSTEM = (
    "You map the column names of a partner's rate sheet to Caravan Logistics' target columns: "
    "carrier_id (the carrier's code), rate_eur_per_kg (price in euros per kilogram) and "
    "valid_from (the date the rate starts). Use only column names that appear in the file; "
    "use null when no column fits."
)


class PipelineError(RuntimeError):
    """The file can't be ingested at all (for example, no column holds the rate)."""


class HeaderMapping(BaseModel):
    columns: dict[str, str | None] = Field(description="target column -> file column or null")


@dataclass
class IngestReport:
    delimiter: str
    mapping: dict[str, str]  # target column -> file column
    decided_by: dict[str, str]  # target column -> "rules" or "model"
    rows: list[dict[str, Any]] = field(default_factory=list)
    quarantine: list[tuple[int, str]] = field(default_factory=list)  # (line number, reason)


def detect_delimiter(text: str) -> str:
    """The separator that appears the same number of times on every one of the first lines."""
    lines = [line for line in text.splitlines() if line.strip()][:6]
    best, best_count = None, 0
    for candidate in DELIMITERS:
        counts = {line.count(candidate) for line in lines}
        if len(counts) == 1 and (count := counts.pop()) > best_count:
            best, best_count = candidate, count
    if best is None:
        raise PipelineError("no separator is used the same way on every line")
    return best


def normalise_header(name: str) -> str:
    """'Carrier Code' -> 'carrier_code', 'EUR/kg' -> 'eur_kg'."""
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def map_by_rules(headers: list[str]) -> dict[str, str]:
    """Target columns we can match by known names (or a very close spelling)."""
    by_name = {normalise_header(header): header for header in headers}
    mapping = {}
    for target, aliases in ALIASES.items():
        for alias in aliases:
            match = get_close_matches(alias, list(by_name), n=1, cutoff=0.85)
            if match:
                mapping[target] = by_name[match[0]]
                break
    return mapping


def map_with_model(
    llm: Any, headers: list[str], missing: list[str], sample: list[list[str]]
) -> dict[str, str]:
    """Ask the mapper agent about the columns rules couldn't place; trust only real column names."""
    question = (
        f"File columns: {headers}\nFirst rows: {sample[:3]}\n"
        f"Find the file column for each of: {missing}."
    )
    messages = [
        {"role": "system", "content": MAPPER_SYSTEM},
        {"role": "user", "content": question},
    ]
    answer = generate_structured(llm, messages, HeaderMapping)
    return {
        target: source
        for target, source in answer.columns.items()
        if target in missing and source in headers
    }


def parse_number(value: str) -> float | None:
    """'0,42 €' -> 0.42, '€1.234,50' -> 1234.5, 'n/a' -> None."""
    text = re.sub(r"[^0-9,.\-]", "", value)
    if not re.search(r"\d", text):
        return None
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")  # 1.234,50
        else:
            text = text.replace(",", "")  # 1,234.50
    else:
        text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def parse_date(value: str) -> str | None:
    """'01.12.2026', '01/12/2026' or '2026-12-01' -> '2026-12-01'."""
    for pattern in DATE_FORMATS:
        try:
            return datetime.strptime(value.strip(), pattern).date().isoformat()
        except ValueError:
            continue
    return None


def clean_row(raw: dict[str, str]) -> tuple[dict[str, Any] | None, str]:
    """One row in the target shape, or None and the reason it goes to quarantine."""
    carrier = raw["carrier_id"].strip().upper()
    if not CARRIER.match(carrier):
        return None, f"carrier_id {raw['carrier_id']!r} is not a carrier code"
    rate = parse_number(raw["rate_eur_per_kg"])
    if rate is None or rate <= 0:
        return None, f"rate {raw['rate_eur_per_kg']!r} is not a price"
    valid_from = parse_date(raw["valid_from"])
    if valid_from is None:
        return None, f"date {raw['valid_from']!r} is not a date"
    return {"carrier_id": carrier, "rate_eur_per_kg": rate, "valid_from": valid_from}, ""


def ingest(text: str, llm: Any | None = None) -> IngestReport:
    """Separator, column mapping, cleaning and quarantine, without ever crashing on a bad row."""
    delimiter = detect_delimiter(text)
    table = [row for row in csv.reader(io.StringIO(text), delimiter=delimiter) if any(row)]
    headers, body = [cell.strip() for cell in table[0]], table[1:]
    mapping = map_by_rules(headers)
    decided_by = dict.fromkeys(mapping, "rules")
    missing = [target for target in TARGET if target not in mapping]
    if missing and llm is not None:
        found = map_with_model(llm, headers, missing, body)
        mapping |= found
        decided_by |= dict.fromkeys(found, "model")
    unmapped = [target for target in TARGET if target not in mapping]
    if unmapped:
        raise PipelineError(f"no column found for: {', '.join(unmapped)}")
    report = IngestReport(delimiter, mapping, decided_by)
    position = {header: number for number, header in enumerate(headers)}
    for line, row in enumerate(body, start=2):
        raw = {
            target: row[position[source]] if position[source] < len(row) else ""
            for target, source in mapping.items()
        }
        cleaned, reason = clean_row(raw)
        if cleaned is None:
            report.quarantine.append((line, reason))
        else:
            report.rows.append(cleaned)
    return report


def write_clean(path: Path, rows: list[dict[str, Any]]) -> None:
    """The clean rows as a standard comma-separated file with the target columns."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=TARGET)
        writer.writeheader()
        writer.writerows(rows)
