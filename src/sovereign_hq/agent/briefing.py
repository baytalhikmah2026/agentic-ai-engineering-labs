"""Shipment briefs: one structured report per shipment, written by the model."""

import json
from collections.abc import Callable

from sovereign_hq.agent.schemas import ShipmentBrief
from sovereign_hq.llm.client import LLM
from sovereign_hq.llm.structured import generate_structured

BRIEF_PROMPT = """You are the shipment analyst of Caravan Logistics.
Write a brief about the shipment record the user gives you.
Risk level: high for cold cargo that has no carrier yet or is held at customs,
medium for any other shipment held at customs or waiting for a carrier, otherwise low.
Reply with one JSON object and nothing else."""


def write_brief(
    llm: LLM, shipment: dict[str, str], on_repair: Callable[[str], None] | None = None
) -> ShipmentBrief:
    """Turn one shipment record into a validated ShipmentBrief."""
    messages = [
        {"role": "system", "content": BRIEF_PROMPT},
        {"role": "user", "content": f"Shipment record: {json.dumps(shipment)}"},
    ]
    return generate_structured(llm, messages, ShipmentBrief, on_repair=on_repair)
