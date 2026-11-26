"""Caravan's side of a negotiation: check the partner, PROBE, verify the BID, sign the contract."""

from dataclasses import dataclass

import jwt
from a2a.client import Client, ClientConfig, ClientFactory
from a2a.helpers import get_data_parts, new_data_part, new_message, new_raw_part, new_text_part
from a2a.types import Message, Role, SendMessageConfiguration, SendMessageRequest, Task, TaskState
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from sovereign_hq.federation.connect import make_client
from sovereign_hq.federation.contract import Contract, open_contract, verify_contract
from sovereign_hq.federation.discovery import discover, fetch_jwks, send_data
from sovereign_hq.federation.keys import key_from_jwks
from sovereign_hq.federation.negotiation import NEGOTIATION_EXT, Bid, Decline, Probe, verify_bid
from sovereign_hq.federation.poe import AttestedResult
from sovereign_hq.federation.ux import CLAIMS_EXT, ModalShift, UserPrefs, shift_answer


class PartnerProblem(RuntimeError):
    """The partner can't be trusted or didn't answer in the agreed format."""


async def request_bid(base_url: str, probe: Probe) -> tuple[Bid | Decline, str]:
    """Return the partner's verified BID and its signed token, or its DECLINE and ""."""
    async with make_client(base_url, 10) as http:
        found = await discover(base_url, http)
    if not found.verified:
        raise PartnerProblem(f"{base_url}: {found.problem}")
    if NEGOTIATION_EXT not in found.extensions:
        raise PartnerProblem(f"{found.name} doesn't speak the PROBE/BID extension")
    answer = await send_data(base_url, probe.model_dump(mode="json"), NEGOTIATION_EXT)
    if answer.get("kind") == "decline":
        return Decline.model_validate(answer), ""
    if answer.get("kind") != "bid":
        raise PartnerProblem(f"{found.name}: {answer.get('reason', 'unexpected answer')}")
    token = str(answer["token"])
    keys = await fetch_jwks(base_url)
    kid = jwt.get_unverified_header(token).get("kid", "")
    bid = verify_bid(token, key_from_jwks(keys, kid), issuer=base_url, requester=probe.requester)
    if (bid.probe_id, bid.weight_kg) != (probe.probe_id, probe.weight_kg):
        raise PartnerProblem(f"{found.name} answered a different PROBE")
    return bid, token


async def accept_offer(partner_url: str, bid: Bid, key: Ed25519PrivateKey) -> Contract:
    """Sign the terms of a BID, ask the partner to countersign, and check what comes back."""
    contract = open_contract(bid, partner_url, key)
    commit = {"kind": "commit", "contract": contract.model_dump(mode="json")}
    answer = await send_data(partner_url, commit, NEGOTIATION_EXT)
    if answer.get("kind") != "countersigned":
        raise PartnerProblem(f"{bid.provider} refused: {answer.get('reason', 'no reason given')}")
    signed = Contract.model_validate(answer["contract"])
    if signed.fingerprint != contract.fingerprint:
        raise PartnerProblem(f"{bid.provider} countersigned different terms")
    problems = verify_contract(signed)
    if problems or signed.provider_signature is None:
        raise PartnerProblem("; ".join(problems) or "not countersigned")
    published = await fetch_jwks(partner_url)
    key_from_jwks(published, signed.provider_signature.kid)  # KeyError: a key they don't publish
    return signed


@dataclass
class ClaimOutcome:
    task: Task
    shift: ModalShift | None = None
    note: str = ""


async def send_task(client: Client, message: Message, config: SendMessageConfiguration) -> Task:
    request = SendMessageRequest(message=message, configuration=config)
    async for response in client.send_message(request):
        if response.HasField("task"):
            return response.task
    raise PartnerProblem("the partner answered without a task")


async def report_damage(
    contract: Contract, text: str, prefs: UserPrefs, photo: bytes | None, voice: bytes | None
) -> ClaimOutcome:
    """Open a claim with the carrier of a contract; answer its modal shift if the user allows."""
    async with make_client(contract.terms.provider_url, 60) as http:
        factory = ClientFactory(ClientConfig(streaming=False, httpx_client=http))
        client = await factory.create_from_url(contract.terms.provider_url)
        config = SendMessageConfiguration(accepted_output_modes=prefs.accepted_modes())
        ids = {"contract_id": contract.terms.contract_id, "weight_kg": contract.terms.weight_kg}
        parts = [new_text_part(text), new_data_part(ids)]
        if voice is not None:
            parts.append(new_raw_part(voice, media_type="audio/wav", filename="driver-note.wav"))
        first = new_message(parts, role=Role.ROLE_USER)
        first.extensions.append(CLAIMS_EXT)
        task = await send_task(client, first, config)
        if task.status.state != TaskState.TASK_STATE_INPUT_REQUIRED:
            return ClaimOutcome(task)
        shift = ModalShift.model_validate(get_data_parts(task.status.message.parts)[0])
        mode = shift_answer(prefs, shift)
        if mode is None:
            return ClaimOutcome(task, shift, "not answered: your preferences don't allow it")
        if photo is None:
            return ClaimOutcome(task, shift, "no photo to send: add --photo")
        follow = new_message(
            [new_raw_part(photo, media_type=mode, filename="damage.png")],
            context_id=task.context_id,
            task_id=task.id,
            role=Role.ROLE_USER,
        )
        follow.extensions.append(CLAIMS_EXT)
        return ClaimOutcome(await send_task(client, follow, config), shift)


async def request_proof(contract: Contract, nonce: str) -> AttestedResult:
    """Ask the contract's carrier to run the cold-chain check in its enclave, with proof."""
    job = {"kind": "execute", "contract_fingerprint": contract.fingerprint, "nonce": nonce}
    answer = await send_data(contract.terms.provider_url, job, NEGOTIATION_EXT)
    if answer.get("kind") != "attested":
        raise PartnerProblem(f"{contract.terms.provider}: {answer.get('reason', 'no proof')}")
    return AttestedResult.model_validate(answer)
