"""Caravan's side of a negotiation: check the partner, PROBE, verify the BID, sign the contract."""

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from sovereign_hq.federation.contract import Contract, open_contract, verify_contract
from sovereign_hq.federation.discovery import discover, fetch_jwks, send_data
from sovereign_hq.federation.keys import key_from_jwks
from sovereign_hq.federation.negotiation import NEGOTIATION_EXT, Bid, Decline, Probe, verify_bid


class PartnerProblem(RuntimeError):
    """The partner can't be trusted or didn't answer in the agreed format."""


async def request_bid(base_url: str, probe: Probe) -> tuple[Bid | Decline, str]:
    """Return the partner's verified BID and its signed token, or its DECLINE and ""."""
    async with httpx.AsyncClient(timeout=10) as http:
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
