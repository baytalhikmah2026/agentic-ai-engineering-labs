"""Tools: the actions an agent may take, each with checked inputs."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from sovereign_hq.core.seed import SeedData


@dataclass(frozen=True)
class Tool:
    """One action: a name, a description for the model, an input model and a function."""

    name: str
    description: str
    args: type[BaseModel]
    func: Callable[[Any], str]

    def describe(self) -> str:
        fields = {name: field.description for name, field in self.args.model_fields.items()}
        return f"- {self.name}: {self.description} Input: {json.dumps(fields)}"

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


def build_tools(seed: SeedData) -> dict[str, Tool]:
    """Create the tools, connected to Caravan Logistics' records."""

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
    ]
    return {tool.name: tool for tool in tools}
