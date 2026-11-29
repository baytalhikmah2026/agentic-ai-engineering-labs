"""Entity verification: who Caravan is, in a form machines can read, check and trust.

- A JSON-LD brand manifest (Schema.org Organization): name, logo, mission, expertise, profiles.
- A did:web identity: a DID document at /.well-known/did.json on our own web address, holding
  the public key that signs for the company.
- A "sameAs" trust graph: a profile counts only if it points back to our website.
- A mission charter signed with that key, and a guardrail that accepts only instructions that
  fit the charter, after checking the charter's signature through the DID document.
"""

from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import jwt
import networkx as nx
import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from jwt.algorithms import OKPAlgorithm

from sovereign_hq.federation.keys import key_id, public_jwk

DID_PATH = "/.well-known/did.json"
DID_CONTEXT = ["https://www.w3.org/ns/did/v1", "https://w3id.org/security/suites/jws-2020/v1"]
WEIGHTS = {"registry": 3, "code": 2, "knowledge": 2, "social": 1}


class BrandError(ValueError):
    """A charter or DID document that can't be trusted."""


def load_yaml(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def did_web(base_url: str) -> str:
    """did:web names a web address; a port's colon is written %3A."""
    return "did:web:" + urlparse(base_url).netloc.replace(":", "%3A")


def did_url(did: str) -> str:
    """Where a did:web document lives. Real domains use https; localhost may use http."""
    host = did.removeprefix("did:web:").replace("%3A", ":")
    scheme = "http" if host.split(":")[0] in ("localhost", "127.0.0.1") else "https"
    return f"{scheme}://{host}{DID_PATH}"


def did_document(did: str, public: Ed25519PublicKey, base_url: str, website: str) -> dict:
    method = f"{did}#{key_id(public)}"
    jwk = {k: v for k, v in public_jwk(public).items() if k in ("kty", "crv", "x")}
    return {
        "@context": DID_CONTEXT,
        "id": did,
        "alsoKnownAs": [website],
        "verificationMethod": [
            {"id": method, "type": "JsonWebKey2020", "controller": did, "publicKeyJwk": jwk}
        ],
        "authentication": [method],
        "assertionMethod": [method],
        "service": [
            {"id": f"{did}#a2a", "type": "A2AAgent", "serviceEndpoint": f"{base_url}/a2a"}
        ],
    }


def brand_manifest(brand: dict, did: str) -> dict:
    """The Schema.org Organization in JSON-LD: what search engines and agents read about us."""
    return {
        "@context": "https://schema.org",
        "@type": "Organization",
        "@id": did,
        "identifier": did,
        "name": brand["name"],
        "legalName": brand["legal_name"],
        "url": brand["website"],
        "logo": brand["logo"],
        "foundingDate": brand["founding_date"],
        "address": {"@type": "PostalAddress", "addressCountry": brand["country"]},
        "description": brand["mission"],
        "knowsAbout": brand["knows_about"],
        "sameAs": brand["same_as"],
    }


def trust_graph(brand: dict, profiles: dict) -> tuple[float, list[tuple[str, str, bool]]]:
    """A profile is confirmed when we link to it AND it links back. Returns (score 0-1, rows)."""
    graph = nx.DiGraph()
    site = brand["website"]
    for url in brand["same_as"]:
        graph.add_edge(site, url)  # our claim: "this profile is us"
    for url, profile in profiles.items():
        graph.add_edge(url, profile["links_to"])  # the profile's own claim
    rows, earned, possible = [], 0, 0
    for url in brand["same_as"]:
        kind = profiles.get(url, {}).get("kind", "social")
        confirmed = graph.has_edge(url, site)
        possible += WEIGHTS[kind]
        earned += WEIGHTS[kind] if confirmed else 0
        rows.append((url, kind, confirmed))
    return (earned / possible if possible else 0.0), rows


def sign_charter(brand: dict, key: Ed25519PrivateKey, did: str) -> str:
    """The mission charter as a JWT signed by the key in our DID document."""
    claims = {"iss": did, "mission": brand["mission"], **brand["charter"]}
    headers = {"kid": f"{did}#{key_id(key.public_key())}", "typ": "charter+jwt"}
    return jwt.encode(claims, key, algorithm="EdDSA", headers=headers)


def verify_charter(token: str, did_doc: dict) -> dict:
    """Find the signing key in the DID document and check the charter with it."""
    kid = jwt.get_unverified_header(token).get("kid", "")
    if kid not in did_doc.get("assertionMethod", []):
        raise BrandError(f"{kid or 'the charter'} is not an assertion key of {did_doc.get('id')}")
    for method in did_doc["verificationMethod"]:
        if method["id"] == kid:
            public = OKPAlgorithm.from_jwk(method["publicKeyJwk"])
            try:
                return jwt.decode(token, public, algorithms=["EdDSA"], issuer=did_doc["id"])
            except jwt.InvalidTokenError as error:
                raise BrandError(f"the charter's signature does not check out: {error}") from None
    raise BrandError(f"{kid} is not in the DID document")


class BrandGuardrail:
    """Accept an instruction only if it fits the charter's topics and touches nothing refused."""

    def __init__(self, charter: dict) -> None:
        self.topics: dict[str, list[str]] = charter["topics"]
        self.refused: list[str] = charter["refused"]

    def check(self, instruction: str) -> tuple[bool, str]:
        text = instruction.lower()
        for phrase in self.refused:
            if phrase in text:
                return False, f"refused: '{phrase}' goes against the charter"
        matched = [topic for topic, words in self.topics.items() if any(w in text for w in words)]
        if not matched:
            return False, "off-mission: no charter topic in this instruction"
        return True, f"on-mission: {', '.join(matched)}"
