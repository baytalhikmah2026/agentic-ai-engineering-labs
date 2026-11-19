"""The key broker: it releases a secret only to an enclave that passes attestation.

Modelled on the Key Broker Service of the Confidential Containers Trustee. The secret travels
encrypted to a key that only the attested enclave holds.
"""

import hashlib
import os
import re
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pydantic import BaseModel, Field

from sovereign_hq.trust.attestation import Quote, Verifier, make_quote
from sovereign_hq.trust.enclave import Enclave

NAME = r"^[a-z0-9-]{1,40}$"  # secret names: lowercase letters, digits and hyphens only


class KeyRequest(BaseModel):
    """An enclave asks for one secret, with its quote and the public key to wrap the secret for."""

    resource: str = Field(pattern=NAME)
    quote: Quote
    public_key: str


class WrappedSecret(BaseModel):
    """The secret, encrypted so that only the requesting enclave can open it."""

    resource: str
    broker_key: str
    nonce: str
    ciphertext: str


class KeyRefused(RuntimeError):
    def __init__(self, reasons: list[str]) -> None:
        super().__init__("; ".join(reasons))
        self.reasons = reasons


def _wrapping_key(shared: bytes, resource: str) -> bytes:
    info = f"shq-kbs:{resource}".encode()
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(shared)


class EnclaveKeyClient:
    """Runs inside the enclave: a fresh key pair whose private half never leaves it."""

    def __init__(self, enclave: Enclave) -> None:
        self.enclave = enclave
        self._private = X25519PrivateKey.generate()

    def public_key(self) -> str:
        return self._private.public_key().public_bytes_raw().hex()

    def request(self, resource: str, nonce: str) -> KeyRequest:
        """The quote's report_data carries the fingerprint of our public key: proof it's ours."""
        report_data = hashlib.sha256(bytes.fromhex(self.public_key())).hexdigest()
        quote = make_quote(self.enclave, nonce, report_data)
        return KeyRequest(resource=resource, quote=quote, public_key=self.public_key())

    def open(self, wrapped: WrappedSecret) -> bytes:
        broker = X25519PublicKey.from_public_bytes(bytes.fromhex(wrapped.broker_key))
        key = _wrapping_key(self._private.exchange(broker), wrapped.resource)
        nonce, ciphertext = bytes.fromhex(wrapped.nonce), bytes.fromhex(wrapped.ciphertext)
        return AESGCM(key).decrypt(nonce, ciphertext, None)


class KeyBroker:
    """Holds the owner's secrets and the release rules; checks attestation before every release."""

    def __init__(self, verifier: Verifier, vault_dir: Path) -> None:
        self.verifier = verifier
        self.vault_dir = vault_dir
        vault_dir.mkdir(parents=True, exist_ok=True)

    def store(self, resource: str, secret: bytes) -> None:
        """The owner puts a secret in the vault."""
        if not re.fullmatch(NAME, resource):
            raise ValueError(f"Use lowercase letters, digits and hyphens: {resource!r}")
        (self.vault_dir / resource).write_bytes(secret)

    def release(self, request: KeyRequest) -> WrappedSecret:
        quote = request.quote
        reasons = [r for r in self.verifier.verify(quote).reasons if r != "all checks passed"]
        if hashlib.sha256(bytes.fromhex(request.public_key)).hexdigest() != quote.report_data:
            reasons.append("binding: the public key is not the one in the attested quote")
        allowed = self.verifier.policy.release_rules.get(request.resource, [])
        if quote.enclave not in allowed:
            reasons.append(f"rule: '{quote.enclave}' may not receive '{request.resource}'")
        secret_path = self.vault_dir / request.resource
        if not secret_path.is_file():
            reasons.append(f"vault: no secret called '{request.resource}'")
        if reasons:
            raise KeyRefused(reasons)
        ephemeral = X25519PrivateKey.generate()
        peer = X25519PublicKey.from_public_bytes(bytes.fromhex(request.public_key))
        key = _wrapping_key(ephemeral.exchange(peer), request.resource)
        nonce = os.urandom(12)
        return WrappedSecret(
            resource=request.resource,
            broker_key=ephemeral.public_key().public_bytes_raw().hex(),
            nonce=nonce.hex(),
            ciphertext=AESGCM(key).encrypt(nonce, secret_path.read_bytes(), None).hex(),
        )
