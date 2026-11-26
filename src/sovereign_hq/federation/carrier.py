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
from sovereign_hq.federation.contract import (
    Contract,
    countersign,
    fingerprint,
    signature_valid,
    terms_from_bid,
)
from sovereign_hq.federation.deals import DealBook, InvalidTransition, NoCapacity
from sovereign_hq.federation.negotiation import (
    NEGOTIATION_EXT,
    Bid,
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
        tags=[
            "logistics",
            "quote",
            "cold-chain" if profile.temperature_controlled else "dry",
            *(lane.tag for lane in profile.lanes),
        ],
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
        self.issued: dict[str, Bid] = {}
        self.say = say

    def handle(self, data: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
        now = now or datetime.now(UTC)
        if data.get("kind") == "probe":
            return self.on_probe(data, now)
        if data.get("kind") == "commit":
            return self.on_commit(data, now)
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
        self.issued[result.bid_id] = result
        self.say(
            f"PROBE {probe.probe_id}: BID {result.bid_id} at {result.price_eur:.2f} EUR, "
            f"{self.book.free_kg(now)} kg still free"
        )
        return {"kind": "bid", "token": sign_bid(result, self.key, self.profile.public_url)}

    def on_commit(self, data: dict[str, Any], now: datetime) -> dict[str, Any]:
        """Countersign only the exact terms of an open BID we issued, signed by the requester."""

        def refuse(reason: str) -> dict[str, Any]:
            self.say(f"COMMIT refused: {reason}")
            return {"kind": "refused", "reason": reason}

        try:
            contract = Contract.model_validate(data.get("contract"))
        except ValidationError:
            return refuse("not a valid contract")
        bid = self.issued.get(contract.terms.bid_id)
        if bid is None:
            return refuse("we never offered this bid")
        if bid.expires_at <= now:
            return refuse("this offer has expired")
        ours = terms_from_bid(bid, self.profile.public_url, contract.terms.contract_id)
        expected = fingerprint(ours)
        if contract.fingerprint != expected or fingerprint(contract.terms) != expected:
            return refuse("the terms differ from our BID")
        if not signature_valid(
            contract.fingerprint, contract.requester_signature, contract.requester_jwk
        ):
            return refuse("the requester's signature is not valid")
        try:
            self.book.move(bid.bid_id, "booked")
        except InvalidTransition:
            return refuse("this offer is no longer open")
        signed = countersign(contract, self.key)
        self.say(f"COMMIT {contract.terms.contract_id}: countersigned {expected[:16]}...")
        return {"kind": "countersigned", "contract": signed.model_dump(mode="json")}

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
