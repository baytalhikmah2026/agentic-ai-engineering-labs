"""The status server: one read-only tool that reports how the headquarters is doing."""

from mcp.server import MCPServer
from pydantic import BaseModel

from sovereign_hq import __version__
from sovereign_hq.core.db import open_db
from sovereign_hq.core.seed import SeedData
from sovereign_hq.core.settings import Settings
from sovereign_hq.mcp_servers import PROJECT_URL


class HQStatus(BaseModel):
    version: str
    shipments: int
    carriers: int
    awaiting_carrier: list[str]
    bookings: int


def build_server(settings: Settings) -> MCPServer:
    """An MCP server named sovereign-hq-status with the hq_status tool."""
    server = MCPServer(
        "sovereign-hq-status",
        title="Sovereign HQ Status",
        description="How the Caravan Logistics headquarters is doing right now.",
        version=__version__,
        website_url=PROJECT_URL,
        instructions="Caravan Logistics headquarters status. Read-only.",
    )

    @server.tool()
    def hq_status() -> HQStatus:
        """Report the headquarters' version, shipments, carriers and bookings."""
        seed = SeedData(settings.data_dir)
        with open_db(settings.state_db) as db:
            bookings = db.execute("SELECT COUNT(*) FROM bookings").fetchone()[0]
        waiting = [
            shipment_id
            for shipment_id, row in seed.shipments.items()
            if row["status"] == "awaiting_carrier"
        ]
        return HQStatus(
            version=__version__,
            shipments=len(seed.shipments),
            carriers=len(seed.carriers),
            awaiting_carrier=waiting,
            bookings=bookings,
        )

    return server
