"""Caravan's side of a negotiation: check the partner, send the PROBE, verify the BID."""

import httpx
import jwt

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
