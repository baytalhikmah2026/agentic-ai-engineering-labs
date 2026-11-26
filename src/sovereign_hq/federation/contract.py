"""Contracts: the agreed terms in one exact text, fingerprinted with SHA-256, signed by both sides.

Two computers can write the same JSON in different ways (key order, spaces, 609.13 vs 609.130).
A signature covers bytes, not meaning, so both sides first turn the terms into one canonical text:
keys sorted, no spaces, UTF-8, and money as whole cents instead of decimal numbers. The SHA-256
of that text is the contract's fingerprint; the requester signs it, the provider countersigns it.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jwt.utils import base64url_decode, base64url_encode
from pydantic import BaseModel

from sovereign_hq.core.ids import new_id
from sovereign_hq.federation.keys import key_from_jwks, key_id, public_jwk
from sovereign_hq.federation.negotiation import Bid


class Terms(BaseModel):
    contract_id: str
    bid_id: str
    requester: str
    provider: str
    provider_url: str
    origin: str
    destination: str
    weight_kg: int
    price_cents: int
    currency: str = "EUR"
    pickup_at: str
    deliver_by: str
    on_time_pct: int
    penalty_cents_per_hour: int


class Signature(BaseModel):
    signer: str
    kid: str
    value: str  # base64url of the Ed25519 signature over the fingerprint


class Contract(BaseModel):
    terms: Terms
    fingerprint: str
    requester_jwk: dict[str, Any]
    requester_signature: Signature
    provider_jwk: dict[str, Any] | None = None
    provider_signature: Signature | None = None


def check_no_floats(value: Any) -> None:
    """Decimal numbers print differently on different systems; contracts use whole numbers."""
    if isinstance(value, float):
        raise TypeError(f"{value!r}: use whole numbers (cents) in contracts")
    if isinstance(value, dict):
        for item in value.values():
            check_no_floats(item)
    if isinstance(value, list):
        for item in value:
            check_no_floats(item)


def canonical_json(value: Any) -> bytes:
    """One exact text for the same data: sorted keys, no spaces, UTF-8, no decimal numbers."""
    check_no_floats(value)
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return text.encode("utf-8")


def fingerprint(terms: Terms) -> str:
    """SHA-256 of the canonical terms, as 64 hex characters."""
    return hashlib.sha256(canonical_json(terms.model_dump())).hexdigest()


def terms_from_bid(bid: Bid, provider_url: str, contract_id: str) -> Terms:
    """The contract terms that follow from a BID, with money in cents and times to the second."""
    return Terms(
        contract_id=contract_id,
        bid_id=bid.bid_id,
        requester=bid.requester,
        provider=bid.provider,
        provider_url=provider_url.rstrip("/"),
        origin=bid.origin,
        destination=bid.destination,
        weight_kg=bid.weight_kg,
        price_cents=round(bid.price_eur * 100),
        pickup_at=bid.pickup_at.isoformat(timespec="seconds"),
        deliver_by=bid.eta.isoformat(timespec="seconds"),
        on_time_pct=round(bid.on_time_pct),
        penalty_cents_per_hour=round(bid.penalty_eur_per_hour * 100),
    )


def sign_fingerprint(digest: str, key: Ed25519PrivateKey, signer: str) -> Signature:
    value = base64url_encode(key.sign(bytes.fromhex(digest))).decode()
    return Signature(signer=signer, kid=key_id(key.public_key()), value=value)


def signature_valid(digest: str, signature: Signature, jwk: dict[str, Any]) -> bool:
    """True when the signature over the fingerprint was made by the key in this JWK."""
    try:
        public = key_from_jwks({"keys": [jwk]}, signature.kid)
        public.verify(base64url_decode(signature.value.encode()), bytes.fromhex(digest))
    except (KeyError, ValueError, InvalidSignature):
        return False
    return key_id(public) == signature.kid


def open_contract(bid: Bid, provider_url: str, key: Ed25519PrivateKey) -> Contract:
    """The requester's half: terms, fingerprint and the requester's signature."""
    terms = terms_from_bid(bid, provider_url, new_id("ctr"))
    digest = fingerprint(terms)
    return Contract(
        terms=terms,
        fingerprint=digest,
        requester_jwk=public_jwk(key.public_key()),
        requester_signature=sign_fingerprint(digest, key, terms.requester),
    )


def countersign(contract: Contract, key: Ed25519PrivateKey) -> Contract:
    """The provider's half: the same fingerprint, signed with the provider's key."""
    return contract.model_copy(
        update={
            "provider_jwk": public_jwk(key.public_key()),
            "provider_signature": sign_fingerprint(
                contract.fingerprint, key, contract.terms.provider
            ),
        }
    )


def verify_contract(contract: Contract) -> list[str]:
    """Everything wrong with a contract; an empty list means terms and both signatures hold."""
    problems = []
    digest = contract.fingerprint
    if fingerprint(contract.terms) != digest:
        problems.append("the terms don't match the fingerprint")
    if not signature_valid(digest, contract.requester_signature, contract.requester_jwk):
        problems.append("the requester's signature is not valid")
    if contract.provider_signature is None or contract.provider_jwk is None:
        problems.append("the provider hasn't signed")
    elif not signature_valid(digest, contract.provider_signature, contract.provider_jwk):
        problems.append("the provider's signature is not valid")
    return problems


def save_contract(folder: Path, contract: Contract) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{contract.terms.contract_id}.json"
    path.write_text(contract.model_dump_json(indent=2), encoding="utf-8")
    return path


def load_contract(path: Path) -> Contract:
    return Contract.model_validate_json(path.read_text(encoding="utf-8"))
