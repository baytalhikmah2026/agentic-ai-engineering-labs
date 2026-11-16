"""Tools: the actions an agent may take, each with checked inputs."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from sovereign_hq.core.db import open_db
from sovereign_hq.core.ids import now_iso
from sovereign_hq.core.seed import SeedData


@dataclass(frozen=True)
class Tool:
    """One action: a name, a description for the model, an input model and a function."""

    name: str
    description: str
    args: type[BaseModel]
    func: Callable[[Any], str]
    requires_approval: bool = False

    def describe(self) -> str:
        fields = {name: field.description for name, field in self.args.model_fields.items()}
        note = " (a human must approve it first)" if self.requires_approval else ""
        return f"- {self.name}: {self.description}{note} Input: {json.dumps(fields)}"

    def run(self, raw_args: dict[str, Any]) -> str:
        try:
            args = self.args.model_validate(raw_args)
        except ValidationError as error:
            first = error.errors()[0]
            field = ".".join(str(part) for part in first["loc"]) or "input"
            return f"Error: invalid input for {self.name}: {field}: {first['msg']}"
        return self.func(args)


class ShipmentArgs(BaseModel):
    shipment_id: str = Field(description="shipment ID such as SHP-1001")


class CarrierArgs(BaseModel):
    temperature_controlled: bool = Field(description="true if the cargo must stay cold")


class CountryArgs(BaseModel):
    country_code: str = Field(description="two-letter country code such as AE")


class BookingArgs(BaseModel):
    shipment_id: str = Field(description="shipment ID such as SHP-1003")
    carrier_id: str = Field(description="carrier ID such as CAR-04")


def build_tools(seed: SeedData, state_db: Path) -> dict[str, Tool]:
    """Create the tools, connected to Caravan Logistics' records and state database."""

    def find_shipment(args: ShipmentArgs) -> str:
        row = seed.shipments.get(args.shipment_id.strip().upper())
        if row is None:
            return f"No shipment with ID {args.shipment_id}."
        return json.dumps(row)

    def list_carriers(args: CarrierArgs) -> str:
        wanted = "true" if args.temperature_controlled else "false"
        rows = [r for r in seed.carriers.values() if r["temperature_controlled"] == wanted]
        return json.dumps(rows)

    def customs_rule(args: CountryArgs) -> str:
        code = args.country_code.strip().upper()
        rule = seed.customs_rules.get(code)
        if rule is None:
            return f"No customs rule for country code {args.country_code}."
        return json.dumps({"country_code": code, **rule})

    def book_carrier(args: BookingArgs) -> str:
        shipment_id = args.shipment_id.strip().upper()
        carrier_id = args.carrier_id.strip().upper()
        shipment = seed.shipments.get(shipment_id)
        carrier = seed.carriers.get(carrier_id)
        if shipment is None or carrier is None:
            return f"Error: unknown shipment {shipment_id} or carrier {carrier_id}."
        needs_cooling = shipment["temperature_controlled"] == "true"
        if needs_cooling and carrier["temperature_controlled"] != "true":
            return f"Error: {carrier_id} has no cooled transport, but {shipment_id} needs it."
        with open_db(state_db) as db:
            booked = db.execute(
                "SELECT carrier_id FROM bookings WHERE shipment_id = ?", (shipment_id,)
            ).fetchone()
            if booked is not None:
                return f"Error: {shipment_id} is already booked with {booked['carrier_id']}."
            db.execute(
                "INSERT INTO bookings (shipment_id, carrier_id, booked_at) VALUES (?, ?, ?)",
                (shipment_id, carrier_id, now_iso()),
            )
        cost = float(shipment["weight_kg"]) * float(carrier["rate_eur_per_kg"])
        return (
            f"Booked {shipment_id} with {carrier['name']} ({carrier_id}). "
            f"Estimated cost: {cost:.2f} EUR."
        )

    tools = [
        Tool("find_shipment", "Look up one shipment by its ID.", ShipmentArgs, find_shipment),
        Tool(
            "list_carriers",
            "List carriers, either with or without cooled transport.",
            CarrierArgs,
            list_carriers,
        ),
        Tool(
            "customs_rule",
            "Get the import documents and checks of a destination country.",
            CountryArgs,
            customs_rule,
        ),
        Tool(
            "book_carrier",
            "Book a carrier for a shipment. This spends company money.",
            BookingArgs,
            book_carrier,
            requires_approval=True,
        ),
    ]
    return {tool.name: tool for tool in tools}
