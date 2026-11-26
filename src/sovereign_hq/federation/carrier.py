"""A partner carrier's agent: its card, and a freight desk that answers PROBEs with signed BIDs."""

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from a2a.helpers import (
    get_data_parts,
    new_data_message,
    new_data_part,
    new_task,
    new_text_message,
    new_text_part,
)
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.tasks import TaskUpdater
from a2a.types import (
    AgentCard,
    AgentExtension,
    AgentSkill,
    Message,
    TaskState,
    UnsupportedOperationError,
)
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import ValidationError

from sovereign_hq.federation import coldchain
from sovereign_hq.federation.card import build_card, identity_extension
from sovereign_hq.federation.contract import (
    Contract,
    Terms,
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
from sovereign_hq.federation.poe import WORKLOAD, run_attested, simulated_logger
from sovereign_hq.federation.ux import CLAIMS_EXT, ModalShift, png_size, render, wav_seconds
from sovereign_hq.trust.enclave import Enclave
from sovereign_hq.trust.hardware import SimulatedCPU

CMR_SDR_PER_KG = 8.33  # the CMR convention's limit on a road carrier's liability
NEEDS_SCOPE = {"probe": "agent:negotiate", "commit": "agent:negotiate", "execute": "agent:execute"}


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
    claims = AgentSkill(
        id="report-damage",
        name="Report damage",
        description="Open a damage claim for a shipment we carry: text, a photo, a voice note.",
        tags=["logistics", "claims"],
        examples=["The pallet arrived with a broken corner; contract ctr-..."],
        input_modes=["text/plain", "application/json", "image/png", "audio/wav"],
        output_modes=["text/plain", "text/markdown", "application/json"],
    )
    negotiation = AgentExtension(
        uri=NEGOTIATION_EXT,
        description="PROBE/BID freight negotiation: send a PROBE, get a signed BID",
        required=True,
    )
    claims_ext = AgentExtension(
        uri=CLAIMS_EXT,
        description="Damage claims as tasks; the agent may ask for a photo (modal shift)",
        required=False,
    )
    identity = identity_extension(profile.organization, profile.website, profile.country)
    return build_card(
        profile.name,
        f"{profile.organization}'s freight desk agent.",
        profile.public_url,
        [skill, claims],
        [negotiation, claims_ext, identity],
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
        trust_dir: Path | None = None,
    ) -> None:
        self.profile = profile
        self.key = key
        self.book = DealBook(profile.capacity_kg)
        self.issued: dict[str, Bid] = {}
        self.booked: dict[str, Terms] = {}
        self.enclave = (
            Enclave(SimulatedCPU(trust_dir), WORKLOAD, Path(coldchain.__file__))
            if trust_dir is not None
            else None
        )
        self.claims: dict[str, dict[str, Any]] = {}
        self.say = say

    def handle(
        self, data: dict[str, Any], now: datetime | None = None, scopes: set[str] | None = None
    ) -> dict[str, Any]:
        """Answer one negotiation message; scopes come from the caller's token (None: no auth)."""
        now = now or datetime.now(UTC)
        needed = NEEDS_SCOPE.get(str(data.get("kind")))
        if scopes is not None and needed and needed not in scopes:
            self.say(f"{str(data.get('kind')).upper()} refused: no {needed} scope")
            return {"kind": "refused", "reason": f"this token lacks the {needed} scope"}
        if data.get("kind") == "probe":
            return self.on_probe(data, now)
        if data.get("kind") == "commit":
            return self.on_commit(data, now)
        if data.get("kind") == "execute":
            return self.on_execute(data)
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
        self.booked[expected] = contract.terms
        self.say(f"COMMIT {contract.terms.contract_id}: countersigned {expected[:16]}...")
        return {"kind": "countersigned", "contract": signed.model_dump(mode="json")}

    def on_execute(self, data: dict[str, Any]) -> dict[str, Any]:
        """Run the cold-chain check for a booked contract inside the enclave, with proof."""
        contract_fingerprint = str(data.get("contract_fingerprint", ""))
        terms = self.booked.get(contract_fingerprint)
        if terms is None:
            return {"kind": "refused", "reason": "no booked contract with this fingerprint"}
        if self.enclave is None:
            return {"kind": "refused", "reason": "this desk has no enclave"}
        trip = datetime.fromisoformat(terms.deliver_by) - datetime.fromisoformat(terms.pickup_at)
        readings = simulated_logger(contract_fingerprint, int(trip.total_seconds() // 3600))
        proof = run_attested(self.enclave, readings, contract_fingerprint, str(data.get("nonce")))
        self.say(f"EXECUTE {WORKLOAD} for {contract_fingerprint[:16]}...: attested")
        return {"kind": "attested", **proof.model_dump()}

    @staticmethod
    def collect(report: dict[str, Any], message: Message) -> None:
        """Add whatever this message brings to the claim: text, IDs, a photo, a voice note."""
        for part in message.parts:
            if part.HasField("text"):
                report["damage"] = f"{report['damage']} {part.text}".strip()
            elif part.HasField("data"):
                data = get_data_parts([part])[0]
                report["contract_id"] = str(data.get("contract_id", report["contract_id"]))
                report["weight_kg"] = int(data.get("weight_kg", report["weight_kg"]))
            elif part.HasField("raw") and part.media_type == "image/png":
                width, height = png_size(part.raw)
                report["photo"] = f"{width}x{height} PNG, {len(part.raw):,} bytes"
            elif part.HasField("raw") and part.media_type == "audio/wav":
                report["voice_note"] = f"{wav_seconds(part.raw)} s"

    async def on_claim(self, context: RequestContext, event_queue: EventQueue) -> None:
        """A damage claim is a task: it waits for a photo, then answers in an accepted format."""
        message, task_id, context_id = context.message, context.task_id, context.context_id
        if message is None or task_id is None or context_id is None:
            return
        if context.current_task is None:
            submitted = TaskState.TASK_STATE_SUBMITTED
            await event_queue.enqueue_event(new_task(task_id, context_id, submitted, [], [message]))
        updater = TaskUpdater(event_queue, task_id, context_id)
        empty = {"contract_id": "", "weight_kg": 0, "damage": "", "photo": "", "voice_note": "none"}
        report = self.claims.setdefault(task_id, empty)
        self.collect(report, message)
        if not report["photo"]:
            shift = ModalShift(to=["image/png"], reason="a photo of the damage, to open the claim")
            ask = updater.new_agent_message(
                [new_data_part(shift.model_dump()), new_text_part(f"Please send {shift.reason}.")]
            )
            self.say(f"CLAIM {task_id[:8]}: asking for a photo (modal shift)")
            await updater.requires_input(ask)
            return
        claim = {
            "claim_id": f"CLM-{task_id[:8]}",
            "contract_id": report["contract_id"],
            "damage": report["damage"],
            "photo": report["photo"],
            "voice_note": report["voice_note"],
            "liability_limit_sdr": round(CMR_SDR_PER_KG * report["weight_kg"], 2),
            "status": "open",
            "next_step": "a surveyor inspects the goods within 48 hours",
        }
        config = context.configuration
        part = render(claim, list(config.accepted_output_modes) if config else [])
        self.say(f"CLAIM {task_id[:8]}: opened, answered as {part.media_type}")
        await updater.add_artifact([part], name="claim")
        await updater.complete()

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        message = context.message
        auth = context.call_context.state.get("auth")  # set when the partner checks tokens
        scopes = set(auth.scopes) if auth is not None else None
        if message is not None and CLAIMS_EXT in message.extensions:
            if scopes is not None and "agent:claims" not in scopes:
                refusal = new_text_message(
                    "This token lacks the agent:claims scope.", context_id=context.context_id
                )
                await event_queue.enqueue_event(refusal)
                return
            await self.on_claim(context, event_queue)
            return
        if message is None or NEGOTIATION_EXT not in message.extensions:
            reply = new_text_message(
                f"I negotiate freight with the PROBE/BID extension: {NEGOTIATION_EXT}",
                context_id=context.context_id,
            )
        else:
            data = get_data_parts(message.parts)
            reply = new_data_message(
                self.handle(data[0] if data else {}, scopes=scopes), context_id=context.context_id
            )
            reply.extensions.append(NEGOTIATION_EXT)
        await event_queue.enqueue_event(reply)

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise UnsupportedOperationError("Offers answer at once; there is nothing to cancel.")
