"""The records server: the headquarters' state database as read-only MCP resources."""

import json
import sqlite3
from pathlib import Path

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ResourceNotFoundError

from sovereign_hq import __version__
from sovereign_hq.core.seed import SeedData
from sovereign_hq.core.settings import Settings
from sovereign_hq.mcp_servers import PROJECT_URL

# The only tables and columns a host may see. Conversations and memory stay private.
PUBLIC_COLUMNS: dict[str, tuple[str, ...]] = {
    "bookings": ("shipment_id", "carrier_id", "booked_at"),
    "approvals": ("approval_id", "created_at", "profile", "action", "status", "decided_at"),
}
ROW_LIMIT = 50


def connect_read_only(path: Path) -> sqlite3.Connection:
    """Open the database so that SQLite itself refuses every write."""
    if not path.exists():
        raise ResourceNotFoundError(f"The state database {path} does not exist yet.")
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    return connection


def as_json(data: object) -> str:
    return json.dumps(data, indent=2)


def build_server(settings: Settings) -> MCPServer:
    """An MCP server named sovereign-hq-records that only reads."""
    server = MCPServer(
        "sovereign-hq-records",
        title="Sovereign HQ Records",
        description="Bookings and approvals of Caravan Logistics, read-only.",
        version=__version__,
        website_url=PROJECT_URL,
        instructions="Caravan Logistics records: bookings and approvals. Read-only.",
    )
    seed = SeedData(settings.data_dir)

    def rows(table: str, where: str = "", params: tuple = ()) -> list[dict]:
        columns = ", ".join(PUBLIC_COLUMNS[table])
        query = f"SELECT {columns} FROM {table} {where} LIMIT {ROW_LIMIT}"
        connection = connect_read_only(settings.state_db)
        try:
            return [dict(row) for row in connection.execute(query, params)]
        finally:
            connection.close()

    @server.resource("records://tables", mime_type="application/json")
    def list_tables() -> str:
        """The tables a host may read, with their public columns and row counts."""
        connection = connect_read_only(settings.state_db)
        try:
            tables = [
                {
                    "table": table,
                    "columns": list(columns),
                    "rows": connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0],
                }
                for table, columns in PUBLIC_COLUMNS.items()
            ]
        finally:
            connection.close()
        return as_json(tables)

    @server.resource("records://tables/{table}", mime_type="application/json")
    def read_table(table: str) -> str:
        """Up to 50 rows of one public table."""
        if table not in PUBLIC_COLUMNS:
            raise ResourceNotFoundError(f"No public table called {table}.")
        return as_json(rows(table))

    @server.resource("records://bookings/{shipment_id}", mime_type="application/json")
    def read_booking(shipment_id: str) -> str:
        """One booking, with the shipment and carrier it connects."""
        shipment_id = shipment_id.strip().upper()
        found = rows("bookings", "WHERE shipment_id = ?", (shipment_id,))
        if not found:
            raise ResourceNotFoundError(f"{shipment_id} has no booking.")
        booking = found[0]
        return as_json(
            {
                **booking,
                "shipment": seed.shipments.get(shipment_id),
                "carrier": seed.carriers.get(booking["carrier_id"]),
            }
        )

    return server
