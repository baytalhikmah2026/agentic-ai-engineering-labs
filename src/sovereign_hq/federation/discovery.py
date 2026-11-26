"""Discovery: read another agent's card, check its signature, and talk to it over A2A."""

import asyncio
import json
from typing import Any
from urllib.parse import urlparse

import httpx
from a2a.client import A2ACardResolver, ClientConfig, ClientFactory
from a2a.helpers import get_data_parts, get_message_text, new_data_message, new_text_message
from a2a.types import AgentCard, Role, SendMessageRequest
from a2a.utils.signing import SignatureVerificationError, create_signature_verifier
from google.protobuf.json_format import MessageToDict
from jwt.utils import base64url_decode
from pydantic import BaseModel

from sovereign_hq.federation.card import IDENTITY_EXT, JWKS_PATH
from sovereign_hq.federation.connect import make_client
from sovereign_hq.federation.keys import key_from_jwks


class Discovered(BaseModel):
    """What our crawler learned about one agent."""

    url: str
    name: str = ""
    organization: str = ""
    country: str = ""
    endpoint: str = ""
    skills: list[str] = []
    tags: list[str] = []
    extensions: list[str] = []
    verified: bool = False
    problem: str = ""


def protected_header(card: AgentCard) -> dict[str, Any]:
    """The signed header of the card's first signature: alg, kid, jku."""
    encoded = card.signatures[0].protected
    return json.loads(base64url_decode(encoded.encode()).decode())


def verify_with_jwks(card: AgentCard, document: dict[str, Any]) -> None:
    """Raise unless one of the card's signatures checks out against these published keys."""
    verifier = create_signature_verifier(
        lambda kid, jku: key_from_jwks(document, kid or ""), ["EdDSA"]
    )
    verifier(card)


async def check_signature(card: AgentCard, base_url: str, http: httpx.AsyncClient) -> str:
    """Return "" when the signature is valid, otherwise the reason it isn't."""
    if not card.signatures:
        return "the card is not signed"
    jku = protected_header(card).get("jku", "")
    if urlparse(jku).netloc != urlparse(base_url).netloc:
        return f"the signing keys live on another site ({jku})"
    try:
        response = await http.get(jku)
        response.raise_for_status()
        verify_with_jwks(card, response.json())
    except (httpx.HTTPError, ValueError, KeyError, SignatureVerificationError) as error:
        return f"signature check failed: {error}"
    return ""


def summarize(base_url: str, card: AgentCard, problem: str) -> Discovered:
    country = ""
    for extension in card.capabilities.extensions:
        if extension.uri == IDENTITY_EXT:
            address = MessageToDict(extension.params).get("address", {})
            country = address.get("addressCountry", "")
    return Discovered(
        url=base_url,
        name=card.name,
        organization=card.provider.organization,
        country=country,
        endpoint=card.supported_interfaces[0].url if card.supported_interfaces else "",
        skills=[skill.id for skill in card.skills],
        tags=list(dict.fromkeys(tag for skill in card.skills for tag in skill.tags)),
        extensions=[extension.uri for extension in card.capabilities.extensions],
        verified=not problem,
        problem=problem,
    )


async def discover(base_url: str, http: httpx.AsyncClient) -> Discovered:
    """Fetch /.well-known/agent-card.json from base_url, check it, and summarize it."""
    try:
        card = await A2ACardResolver(http, base_url).get_agent_card()
    except Exception as error:  # an unreachable site or a broken card is a result, not a crash
        return Discovered(url=base_url, problem=f"no agent card: {error}")
    return summarize(base_url, card, await check_signature(card, base_url, http))


async def discover_url(url: str) -> Discovered:
    async with make_client(url, 10) as http:
        return await discover(url, http)


async def crawl(urls: list[str]) -> list[Discovered]:
    """Discover several agents at the same time."""
    return list(await asyncio.gather(*(discover_url(url) for url in urls)))


async def ask_agent(base_url: str, text: str) -> str:
    """Send one text message to an agent over A2A and return its text reply."""
    async with make_client(base_url, 300) as http:  # some agents think for minutes
        factory = ClientFactory(ClientConfig(streaming=False, httpx_client=http))
        client = await factory.create_from_url(base_url)
        request = SendMessageRequest(message=new_text_message(text, role=Role.ROLE_USER))
        async for response in client.send_message(request):
            if response.HasField("message"):
                return get_message_text(response.message)
        return ""


async def send_data(base_url: str, data: dict[str, Any], extension: str) -> dict[str, Any]:
    """Send one data part under an extension over A2A; return the data part that comes back."""
    async with make_client(base_url, 60) as http:
        factory = ClientFactory(ClientConfig(streaming=False, httpx_client=http))
        client = await factory.create_from_url(base_url)
        message = new_data_message(data, role=Role.ROLE_USER)
        message.extensions.append(extension)
        async for response in client.send_message(SendMessageRequest(message=message)):
            if response.HasField("message"):
                parts = get_data_parts(response.message.parts)
                if parts:
                    return parts[0]
                return {"kind": "error", "reason": get_message_text(response.message)}
        return {"kind": "error", "reason": "no answer"}


async def fetch_jwks(base_url: str) -> dict[str, Any]:
    """The agent's published keys, from the same site as its card."""
    async with make_client(base_url, 10) as http:
        response = await http.get(base_url.rstrip("/") + JWKS_PATH)
        response.raise_for_status()
        return response.json()
