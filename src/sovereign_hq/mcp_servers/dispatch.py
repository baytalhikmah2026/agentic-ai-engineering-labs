"""The dispatch server: freight quotes, and the team's best ways of working as prompts."""

import json
from pathlib import Path
from typing import Annotated

from mcp import MCPError
from mcp.server import MCPServer
from mcp.server.mcpserver import (
    AcceptedElicitation,
    AssistantMessage,
    Elicit,
    ElicitationResult,
    Message,
    Resolve,
    Sample,
    UserMessage,
)
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import (
    INVALID_PARAMS,
    CreateMessageResult,
    SamplingMessage,
    TextContent,
    ToolAnnotations,
)
from pydantic import BaseModel, Field

from sovereign_hq import __version__
from sovereign_hq.agent.profiles import AgentProfile, load_profile
from sovereign_hq.agent.tools import build_tools
from sovereign_hq.core.seed import SeedData
from sovereign_hq.core.settings import Settings
from sovereign_hq.mcp_servers import PROJECT_URL
from sovereign_hq.mcp_servers.records import connect_read_only

EXPRESS_SURCHARGE = 0.25  # express handling: +25% of the base price
INSURANCE_RATE = 0.003  # cargo insurance: 0.3% of the declared value
SUMMARY_TOKENS = 200  # the most we ask the client's model to write
SUMMARY_CHARS = 600  # the most we pass on, whatever comes back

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


class CarrierChoice(BaseModel):
    """The form the person fills in when the server asks which carrier to book."""

    carrier_id: str = Field(description="carrier ID from the list, e.g. CAR-04")
    confirm: bool = Field(description="book it now?")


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


def frame(profile: AgentProfile, context: dict, task: str, output: str) -> str:
    """One fixed shape for every prompt: role, rules, facts, task and output format."""
    rules = "\n".join(f"- {rule}" for rule in profile.boundaries)
    return (
        f"ROLE\n{profile.persona}\nGoal: {profile.goal}\n\n"
        f"RULES\n{rules}\n- Use only the facts below.\n\n"
        f"FACTS\n{json.dumps(context, indent=2)}\n\n"
        f"TASK\n{task}\n\n"
        f"OUTPUT FORMAT\n{output}\nStyle: {profile.style}"
    )


def build_server(settings: Settings) -> MCPServer:
    """An MCP server named sovereign-hq-dispatch."""
    server = MCPServer(
        "sovereign-hq-dispatch",
        title="Sovereign HQ Dispatch Desk",
        description="Freight quotes and the dispatch team's prompt templates.",
        version=__version__,
        website_url=PROJECT_URL,
        instructions="Caravan Logistics dispatch desk: freight quotes and team prompts.",
    )
    seed = SeedData(settings.data_dir)

    def shipment_or_error(shipment_id: str) -> dict:
        shipment = seed.shipments.get(shipment_id.strip().upper())
        if shipment is None:
            raise MCPError(INVALID_PARAMS, f"No shipment with ID {shipment_id}.")
        return shipment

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

    def allowed_carriers(shipment: dict) -> list[dict]:
        """Every carrier for normal cargo; only cooled carriers for cold cargo."""
        cold = shipment["temperature_controlled"] == "true"
        return [
            c for c in seed.carriers.values() if c["temperature_controlled"] == "true" or not cold
        ]

    def ask_for_carrier(shipment_id: str) -> Elicit[CarrierChoice]:
        """Resolver: pause the booking and ask the person which carrier to use."""
        shipment = seed.shipments.get(shipment_id)
        if shipment is None:
            raise ToolError(f"No shipment with ID {shipment_id}.")
        weight = float(shipment["weight_kg"])
        options = "\n".join(
            f"- {c['carrier_id']} {c['name']}: {weight * float(c['rate_eur_per_kg']):.2f} EUR,"
            f" {c['on_time_pct']}% on time"
            for c in allowed_carriers(shipment)
        )
        return Elicit(
            f"Which carrier should take {shipment_id} ({shipment['cargo']}, {weight:g} kg,"
            f" {shipment['origin']} to {shipment['destination']})?\n{options}",
            CarrierChoice,
        )

    book = build_tools(seed, settings.state_db)["book_carrier"]

    @server.tool(annotations=ToolAnnotations(title="Book a carrier", destructive_hint=False))
    def book_shipment(
        shipment_id: ShipmentId,
        choice: Annotated[ElicitationResult[CarrierChoice], Resolve(ask_for_carrier)],
    ) -> str:
        """Book a carrier for a shipment. Asks the person which carrier, and for a final yes."""
        if not isinstance(choice, AcceptedElicitation):
            return f"Nothing booked: the person chose to {choice.action}."
        if not choice.data.confirm:
            return "Nothing booked: the person did not confirm."
        carrier_id = choice.data.carrier_id.strip().upper()
        allowed = [c["carrier_id"] for c in allowed_carriers(seed.shipments[shipment_id])]
        if carrier_id not in allowed:
            offered = ", ".join(allowed)
            raise ToolError(f"{carrier_id} is not one of the offered carriers: {offered}.")
        answer = book.run({"shipment_id": shipment_id, "carrier_id": carrier_id})
        if answer.startswith("Error:"):
            raise ToolError(answer.removeprefix("Error: "))
        return answer

    def write_summary(shipment_id: str) -> Sample:
        """Resolver: ask the client's model to turn our records into a customer summary."""
        shipment = seed.shipments.get(shipment_id)
        if shipment is None:
            raise ToolError(f"No shipment with ID {shipment_id}.")
        facts = {**shipment, "booked_with": booked_carrier(settings.state_db, shipment_id)}
        request = (
            "Write a three-sentence status summary for the customer of this shipment. "
            f"Mention {shipment_id}. Use only these facts:\n{json.dumps(facts, indent=2)}"
        )
        return Sample(
            [SamplingMessage(role="user", content=TextContent(type="text", text=request))],
            max_tokens=SUMMARY_TOKENS,
            system_prompt="You write short, friendly, factual logistics updates.",
            temperature=0.2,
        )

    @server.tool(annotations=ToolAnnotations(title="Customer summary", read_only_hint=True))
    def summarize_for_customer(
        shipment_id: ShipmentId,
        draft: Annotated[CreateMessageResult, Resolve(write_summary)],
    ) -> str:
        """A short customer summary of one shipment, written by the client's AI model."""
        text = draft.content.text.strip() if draft.content.type == "text" else ""
        if not text:
            raise ToolError("The client's model returned no text.")
        return f"{shipment_id} summary (model: {draft.model}):\n{text[:SUMMARY_CHARS]}"

    @server.prompt(title="Carrier plan (Dana, dispatcher)")
    def carrier_plan(shipment_id: str) -> list[Message]:
        """Plan the carrier for one shipment the way the dispatcher does."""
        shipment = shipment_or_error(shipment_id)
        text = frame(
            load_profile("dispatcher", settings.profiles_dir),
            {"shipment": shipment, "allowed_carriers": allowed_carriers(shipment)},
            f"Recommend one carrier for {shipment['shipment_id']}. "
            "Weigh the on-time record first, then the price per kg.",
            "Recommended carrier: <carrier ID> (<name>)\n"
            "Why: <one sentence>\n"
            "Next step: <one sentence>",
        )
        return [UserMessage(text)]

    @server.prompt(title="Customs checklist (Omar, customs clerk)")
    def customs_checklist(shipment_id: str) -> list[Message]:
        """List what customs needs for one shipment, the way the customs clerk does."""
        shipment = shipment_or_error(shipment_id)
        country = shipment["destination"].split()[-1]
        text = frame(
            load_profile("customs_clerk", settings.profiles_dir),
            {"shipment": shipment, "customs_rule": seed.customs_rules.get(country)},
            f"List the documents and checks {shipment['shipment_id']} needs to enter {country}.",
            "1. <document>\n2. <document>\n...\n"
            "Cold-chain inspection: <yes or no>\n"
            "Expected clearance: <days> days",
        )
        return [UserMessage(text)]

    @server.prompt(title="Customer update (Dana, dispatcher)")
    def customer_update(shipment_id: str, tone: str = "friendly") -> list[Message]:
        """A short status e-mail to the customer, in a formal or friendly tone."""
        if tone not in ("formal", "friendly"):
            raise MCPError(INVALID_PARAMS, "tone must be formal or friendly.")
        shipment = shipment_or_error(shipment_id)
        text = frame(
            load_profile("dispatcher", settings.profiles_dir),
            {"shipment": shipment},
            f"Write a {tone} status e-mail to {shipment['customer']} about this shipment. "
            "Use at most 80 words, and never promise a date that is not in the facts.",
            "A subject line, then the e-mail body, signed 'Dana, Caravan Logistics'.",
        )
        opening = f"Subject: Update on your shipment {shipment['shipment_id']}\n\n"
        return [UserMessage(text), AssistantMessage(opening)]

    return server
