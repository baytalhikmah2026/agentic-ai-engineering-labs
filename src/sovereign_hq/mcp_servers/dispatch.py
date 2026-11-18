"""The dispatch server: tools that work out freight quotes for Caravan Logistics."""

from pathlib import Path
from typing import Annotated

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from sovereign_hq import __version__
from sovereign_hq.core.seed import SeedData
from sovereign_hq.core.settings import Settings
from sovereign_hq.mcp_servers.records import connect_read_only

EXPRESS_SURCHARGE = 0.25  # express handling: +25% of the base price
INSURANCE_RATE = 0.003  # cargo insurance: 0.3% of the declared value

ShipmentId = Annotated[str, Field(pattern=r"^SHP-\d{4}$", description="shipment ID, e.g. SHP-1004")]
CarrierId = Annotated[str, Field(pattern=r"^CAR-\d{2}$", description="carrier ID, e.g. CAR-01")]


class Quote(BaseModel):
    shipment_id: str
    carrier_id: str
    carrier: str
    weight_kg: float
    base_eur: float
    express_eur: float
    insurance_eur: float
    total_eur: float
    already_booked_with: str | None


def booked_carrier(state_db: Path, shipment_id: str) -> str | None:
    """The carrier a shipment is already booked with, read through a read-only connection."""
    if not state_db.exists():
        return None
    connection = connect_read_only(state_db)
    try:
        row = connection.execute(
            "SELECT carrier_id FROM bookings WHERE shipment_id = ?", (shipment_id,)
        ).fetchone()
    finally:
        connection.close()
    return row["carrier_id"] if row else None


def build_server(settings: Settings) -> MCPServer:
    """An MCP server named sovereign-hq-dispatch."""
    server = MCPServer(
        "sovereign-hq-dispatch",
        version=__version__,
        instructions="Caravan Logistics dispatch desk: freight quotes.",
    )
    seed = SeedData(settings.data_dir)

    @server.tool(annotations=ToolAnnotations(title="Freight quote", read_only_hint=True))
    def quote_shipment(
        shipment_id: ShipmentId,
        carrier_id: CarrierId,
        express: Annotated[bool, Field(description="express handling (+25%)")] = False,
        declared_value_eur: Annotated[
            float, Field(ge=0, le=5_000_000, description="cargo value to insure, in EUR")
        ] = 0.0,
    ) -> Quote:
        """Price a shipment with one carrier: base rate, express handling and insurance."""
        shipment = seed.shipments.get(shipment_id)
        carrier = seed.carriers.get(carrier_id)
        if shipment is None:
            raise ToolError(f"No shipment with ID {shipment_id}.")
        if carrier is None:
            raise ToolError(f"No carrier with ID {carrier_id}.")
        cooled = carrier["temperature_controlled"] == "true"
        if shipment["temperature_controlled"] == "true" and not cooled:
            raise ToolError(f"{shipment_id} needs cooled transport, and {carrier_id} has none.")
        weight = float(shipment["weight_kg"])
        base = round(weight * float(carrier["rate_eur_per_kg"]), 2)
        express_part = round(base * EXPRESS_SURCHARGE, 2) if express else 0.0
        insurance = round(declared_value_eur * INSURANCE_RATE, 2)
        return Quote(
            shipment_id=shipment_id,
            carrier_id=carrier_id,
            carrier=carrier["name"],
            weight_kg=weight,
            base_eur=base,
            express_eur=express_part,
            insurance_eur=insurance,
            total_eur=round(base + express_part + insurance, 2),
            already_booked_with=booked_carrier(settings.state_db, shipment_id),
        )

    return server
