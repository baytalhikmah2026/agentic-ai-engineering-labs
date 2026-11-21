"""Self-healing ingestion: odd separators, odd names and odd numbers don't crash the pipeline."""

import pytest
from helpers import FakeLLM

from sovereign_hq.healing.pipeline import PipelineError, ingest, parse_number

PIPES = (
    "Carrier Code|EUR/kg|Start|Notes\n"
    "CAR-01|0,42 €|01.12.2026|road, standard\n"
    "CAR-04|n/a|2026-12-01|price on request\n"
    "Rhine|0.40|2026-12-01|\n"
)
SPANISH = "Transportista;Tarifa (EUR/kg);Vigente desde\nCAR-02;0,19;2026-12-01\n"


def test_separator_names_and_values_are_healed_by_rules():
    report = ingest(PIPES)
    assert report.delimiter == "|"
    assert report.mapping == {
        "carrier_id": "Carrier Code",
        "rate_eur_per_kg": "EUR/kg",
        "valid_from": "Start",
    }
    assert set(report.decided_by.values()) == {"rules"}
    assert report.rows == [
        {"carrier_id": "CAR-01", "rate_eur_per_kg": 0.42, "valid_from": "2026-12-01"}
    ]
    assert [line for line, _ in report.quarantine] == [3, 4]
    assert parse_number("€1.234,50") == 1234.5 and parse_number("n/a") is None


def test_the_mapper_agent_places_unknown_names_but_only_real_columns_count():
    with pytest.raises(PipelineError):
        ingest(SPANISH)  # no rule knows these names, and there's no model
    wrong = {
        "carrier_id": "Transportista",
        "rate_eur_per_kg": "Tarifa (EUR/kg)",
        "valid_from": "Fecha",
    }
    with pytest.raises(PipelineError, match="valid_from"):
        ingest(SPANISH, FakeLLM([{"columns": wrong}]))  # "Fecha" is not a column of this file
    right = wrong | {"valid_from": "Vigente desde"}
    report = ingest(SPANISH, FakeLLM([{"columns": right}]))
    assert report.delimiter == ";" and set(report.decided_by.values()) == {"model"}
    assert report.rows[0]["rate_eur_per_kg"] == 0.19
