"""Each agent's Ed25519 key pair: the private half stays in its folder, the public half is shared.

The public half travels as a JWK (JSON Web Key) inside a JWK Set at /.well-known/jwks.json, so a
partner can check everything the agent signs: its agent card now, its offers and contracts later.
"""

import hashlib
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from jwt import PyJWK
from jwt.algorithms import OKPAlgorithm


def agent_key(folder: Path, agent: str) -> Ed25519PrivateKey:
    """Load the agent's private key from <folder>/keys/<agent>.pem, creating it the first time."""
    path = folder / "keys" / f"{agent}.pem"
    if path.exists():
        key = serialization.load_pem_private_key(path.read_bytes(), password=None)
        if not isinstance(key, Ed25519PrivateKey):
            raise ValueError(f"{path} is not an Ed25519 key")
        return key
    path.parent.mkdir(parents=True, exist_ok=True)
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    path.write_bytes(pem)
    return key


def key_id(public: Ed25519PublicKey) -> str:
    """A short, stable name for a public key: the first 16 hex characters of its SHA-256."""
    raw = public.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return hashlib.sha256(raw).hexdigest()[:16]


def public_jwk(public: Ed25519PublicKey) -> dict[str, Any]:
    """The public key as a JWK: kty OKP, crv Ed25519, x = the key, plus its kid."""
    jwk = OKPAlgorithm.to_jwk(public, as_dict=True)
    return {**jwk, "kid": key_id(public), "alg": "EdDSA", "use": "sig"}


def jwks(public: Ed25519PublicKey) -> dict[str, Any]:
    """A JWK Set with one key, ready to publish."""
    return {"keys": [public_jwk(public)]}


def key_from_jwks(document: dict[str, Any], kid: str) -> Ed25519PublicKey:
    """Find the Ed25519 public key with this kid in a published JWK Set."""
    for jwk in document.get("keys", []):
        if jwk.get("kid") == kid:
            key = PyJWK(jwk).key
            if isinstance(key, Ed25519PublicKey):
                return key
    raise KeyError(f"no Ed25519 key with kid {kid}")
