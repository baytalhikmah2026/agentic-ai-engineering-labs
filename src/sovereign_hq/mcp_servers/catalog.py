"""Eight small MCP servers, one per data source of the headquarters."""

import json

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from sovereign_hq import __version__
from sovereign_hq.agent.tools import build_tools
from sovereign_hq.core.seed import SeedData
from sovereign_hq.core.settings import Settings
from sovereign_hq.mcp_servers import PROJECT_URL
from sovereign_hq.memory.archive import ArchiveMemory, build_archive_tools
from sovereign_hq.memory.blackboard import Blackboard, build_blackboard_tools
from sovereign_hq.memory.graph import build_graph_tools


def small_server(short: str, title: str, about: str) -> MCPServer:
    """A server with the same identity pattern as status, records and dispatch."""
    return MCPServer(
        f"sovereign-hq-{short}",
        title=title,
        description=about,
        version=__version__,
        website_url=PROJECT_URL,
        instructions=about,
    )


def build_carriers(settings: Settings) -> MCPServer:
    server = small_server("carriers", "Carriers", "The carriers Caravan Logistics works with.")
    seed = SeedData(settings.data_dir)

    @server.tool()
    def lookup(carrier_id: str) -> str:
        """One carrier by its ID, such as CAR-03."""
        row = seed.carriers.get(carrier_id.strip().upper())
        if row is None:
            raise ToolError(f"No carrier with ID {carrier_id}.")
        return json.dumps(row)

    @server.tool()
    def cooled_carriers() -> str:
        """All carriers with temperature-controlled transport."""
        rows = [r for r in seed.carriers.values() if r["temperature_controlled"] == "true"]
        return json.dumps(rows)

    return server


def build_shipments(settings: Settings) -> MCPServer:
    server = small_server("shipments", "Shipments", "Caravan Logistics shipments and their status.")
    seed = SeedData(settings.data_dir)

    @server.tool()
    def lookup(shipment_id: str) -> str:
        """One shipment by its ID, such as SHP-1003."""
        row = seed.shipments.get(shipment_id.strip().upper())
        if row is None:
            raise ToolError(f"No shipment with ID {shipment_id}.")
        return json.dumps(row)

    @server.tool()
    def by_status(status: str) -> str:
        """Shipment IDs with one status, such as in_transit or customs_hold."""
        found = [i for i, row in seed.shipments.items() if row["status"] == status.strip()]
        return ", ".join(found) or f"No shipments with status {status}."

    return server


def build_customs(settings: Settings) -> MCPServer:
    server = small_server("customs", "Customs rules", "Import rules per destination country.")
    rule = build_tools(SeedData(settings.data_dir), settings.state_db)["customs_rule"]

    @server.tool()
    def lookup(country_code: str) -> str:
        """The customs rule of a country, by two-letter code such as SA."""
        return rule.run({"country_code": country_code})

    return server


def build_fx(settings: Settings) -> MCPServer:
    server = small_server("fx", "Exchange rates", "Example exchange rates for quotes (not live).")
    table = json.loads((settings.data_dir / "seed" / "fx_rates.json").read_text(encoding="utf-8"))

    @server.tool()
    def convert(amount: float, from_currency: str, to_currency: str) -> str:
        """Convert an amount between currencies, such as 1515 EUR to SAR."""
        rates = table["rates"]
        source, target = from_currency.strip().upper(), to_currency.strip().upper()
        if source not in rates or target not in rates:
            raise ToolError(f"Known currencies: {', '.join(sorted(rates))}.")
        result = amount / rates[source] * rates[target]
        return f"{amount:.2f} {source} = {result:.2f} {target} (example rates of {table['date']})"

    return server


def build_docs(settings: Settings) -> MCPServer:
    server = small_server("docs", "Company documents", "Keyword search in the company handbooks.")

    @server.tool()
    def search(keyword: str) -> str:
        """Lines of the handbooks that contain a keyword (at most five)."""
        word = keyword.strip().lower()
        hits = []
        for path in sorted(settings.docs_dir.glob("*.md")):
            for line in path.read_text(encoding="utf-8").splitlines():
                if word and word in line.lower():
                    hits.append(f"{path.name}: {line.strip()}")
        return "\n".join(hits[:5]) or f"No handbook line mentions {keyword!r}."

    return server


def build_people(settings: Settings) -> MCPServer:
    server = small_server("people", "People and companies", "Who is who, from the knowledge graph.")
    who_is = build_graph_tools(settings.graph_path)["who_is"]

    @server.tool()
    def lookup(name: str) -> str:
        """Who a person or company is and how they are connected, such as Leila."""
        return who_is.run({"name": name})

    return server


def build_board(settings: Settings) -> MCPServer:
    server = small_server("board", "Team blackboard", "The notes on the team blackboard (Redis).")
    read_board = build_blackboard_tools(Blackboard(settings.redis_url), None)["read_board"]

    @server.tool()
    def read(namespace: str) -> str:
        """The notes of one blackboard section, such as dispatch or customs."""
        return read_board.run({"namespace": namespace})

    return server


def build_archive(settings: Settings) -> MCPServer:
    server = small_server("archive", "Conversation archive", "Older conversations (Parquet).")
    archive = ArchiveMemory(settings.archive_dir)

    @server.tool()
    def search(user_id: str, keyword: str) -> str:
        """Archived messages of one user that contain a keyword, such as anna and vaccine."""
        return build_archive_tools(archive, user_id)["search_archive"].run({"keyword": keyword})

    return server
