"""Agent cards: an agent's machine-readable business card, signed with its key.

A2A 1.0 publishes the card at /.well-known/agent-card.json. It says who runs the agent (provider),
where to send messages (supported interfaces), what it can do (skills), which data formats it reads
and writes (input and output modes), and which protocol extensions it speaks.
"""

from typing import Any

from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentExtension,
    AgentInterface,
    AgentProvider,
    AgentSkill,
)
from a2a.utils.signing import create_agent_card_signer
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from google.protobuf.json_format import MessageToDict, ParseDict
from google.protobuf.struct_pb2 import Struct

from sovereign_hq.federation.keys import key_id

A2A_PATH = "/a2a"
JWKS_PATH = "/.well-known/jwks.json"
IDENTITY_EXT = "https://caravan.example/a2a/ext/identity/v1"


def identity_document(organization: str, website: str, country: str) -> dict[str, Any]:
    """Who stands behind the agent, as Schema.org linked data (JSON-LD)."""
    return {
        "@context": "https://schema.org",
        "@type": "Organization",
        "name": organization,
        "url": website,
        "address": {"@type": "PostalAddress", "addressCountry": country},
    }


def identity_extension(organization: str, website: str, country: str) -> AgentExtension:
    params = ParseDict(identity_document(organization, website, country), Struct())
    return AgentExtension(
        uri=IDENTITY_EXT,
        description="Who runs this agent, as Schema.org JSON-LD",
        required=False,
        params=params,
    )


def build_card(
    name: str,
    description: str,
    base_url: str,
    skills: list[AgentSkill],
    extensions: list[AgentExtension],
    organization: str = "Caravan Logistics",
    website: str = "https://caravan.example",
) -> AgentCard:
    """A complete A2A 1.0 card for an agent reachable at base_url."""
    return AgentCard(
        name=name,
        description=description,
        version="1.0.0",
        supported_interfaces=[
            AgentInterface(
                url=base_url.rstrip("/") + A2A_PATH,
                protocol_binding="JSONRPC",
                protocol_version="1.0",
            )
        ],
        provider=AgentProvider(organization=organization, url=website),
        capabilities=AgentCapabilities(
            streaming=False, push_notifications=False, extensions=extensions
        ),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        skills=skills,
    )


def hq_card(base_url: str) -> AgentCard:
    """Caravan HQ's own card: partners can ask it where a shipment is."""
    track = AgentSkill(
        id="track-shipment",
        name="Track a shipment",
        description="Current status, route and ETA of a Caravan shipment, by its SHP- number.",
        tags=["logistics", "tracking"],
        examples=["Where is SHP-1001?"],
        input_modes=["text/plain"],
        output_modes=["text/plain"],
    )
    return build_card(
        "Caravan HQ Dispatcher",
        "Caravan Logistics' headquarters agent for cross-border freight.",
        base_url,
        [track],
        [identity_extension("Caravan Logistics", "https://caravan.example", "NL")],
    )


def sign_card(card: AgentCard, key: Ed25519PrivateKey, base_url: str) -> AgentCard:
    """Add a JWS signature (EdDSA) that covers the whole card; jku says where our keys live."""
    signer = create_agent_card_signer(
        signing_key=key,
        protected_header={
            "alg": "EdDSA",
            "kid": key_id(key.public_key()),
            "jku": base_url.rstrip("/") + JWKS_PATH,
            "typ": "JOSE",
        },
    )
    return signer(card)


def card_json(card: AgentCard) -> dict[str, Any]:
    """The card as JSON, the way it travels over HTTP."""
    return MessageToDict(card)
