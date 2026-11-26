"""A partner carrier's agent: its card, and a freight desk that answers PROBEs with signed BIDs."""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from a2a.helpers import get_data_parts, new_data_message, new_text_message
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.types import AgentCard, AgentExtension, AgentSkill, UnsupportedOperationError
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import ValidationError

from sovereign_hq.federation.card import build_card, identity_extension
from sovereign_hq.federation.deals import DealBook, NoCapacity
from sovereign_hq.federation.negotiation import (
    NEGOTIATION_EXT,
    Decline,
    PartnerProfile,
    Probe,
    quote,
    sign_bid,
)


def partner_card(profile: PartnerProfile) -> AgentCard:
    """The carrier's card: one skill, and the negotiation extension it insists on."""
    lanes = ", ".join(f"{lane.origin} -> {lane.destination}" for lane in profile.lanes)
    skill = AgentSkill(
        id="freight-quote",
        name="Freight quote",
        description=f"Signed price offers (BIDs) for these lanes: {lanes}.",
        tags=["logistics", "quote", "cold-chain" if profile.temperature_controlled else "dry"],
        examples=["A PROBE data part under the negotiation extension"],
        input_modes=["application/json"],
        output_modes=["application/json"],
    )
    negotiation = AgentExtension(
        uri=NEGOTIATION_EXT,
        description="PROBE/BID freight negotiation: send a PROBE, get a signed BID",
        required=True,
    )
    identity = identity_extension(profile.organization, profile.website, profile.country)
    return build_card(
        profile.name,
        f"{profile.organization}'s freight desk agent.",
        profile.public_url,
        [skill],
        [negotiation, identity],
        organization=profile.organization,
        website=profile.website,
    )


class CarrierDesk(AgentExecutor):
    """Answers each PROBE with a signed BID or a polite DECLINE."""

    def __init__(
        self,
        profile: PartnerProfile,
        key: Ed25519PrivateKey,
        say: Callable[[str], None] = lambda text: None,
    ) -> None:
        self.profile = profile
        self.key = key
        self.book = DealBook(profile.capacity_kg)
        self.say = say

    def handle(self, data: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
        now = now or datetime.now(UTC)
        if data.get("kind") == "probe":
            return self.on_probe(data, now)
        return {"kind": "error", "reason": f"unknown message kind {data.get('kind')!r}"}

    def on_probe(self, data: dict[str, Any], now: datetime) -> dict[str, Any]:
        try:
            probe = Probe.model_validate(data)
        except ValidationError as error:
            problems = error.error_count()
            return {"kind": "error", "reason": f"not a valid PROBE ({problems} problems)"}
        result = quote(self.profile, probe, now)
        if isinstance(result, Decline):
            self.say(f"PROBE {probe.probe_id}: declined, {result.reason}")
            return result.model_dump(mode="json")
        try:
            self.book.reserve(result, now)
        except NoCapacity as error:
            self.say(f"PROBE {probe.probe_id}: declined, {error}")
            return Decline(
                probe_id=probe.probe_id, provider=self.profile.partner_id, reason=str(error)
            ).model_dump(mode="json")
        self.say(
            f"PROBE {probe.probe_id}: BID {result.bid_id} at {result.price_eur:.2f} EUR, "
            f"{self.book.free_kg(now)} kg still free"
        )
        return {"kind": "bid", "token": sign_bid(result, self.key, self.profile.public_url)}

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        message = context.message
        if message is None or NEGOTIATION_EXT not in message.extensions:
            reply = new_text_message(
                f"I negotiate freight with the PROBE/BID extension: {NEGOTIATION_EXT}",
                context_id=context.context_id,
            )
        else:
            data = get_data_parts(message.parts)
            reply = new_data_message(
                self.handle(data[0] if data else {}), context_id=context.context_id
            )
            reply.extensions.append(NEGOTIATION_EXT)
        await event_queue.enqueue_event(reply)

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise UnsupportedOperationError("Offers answer at once; there is nothing to cancel.")
