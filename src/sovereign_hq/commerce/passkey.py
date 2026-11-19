"""Biometric-gated approval with WebAuthn (passkeys), checked by py_webauthn.

SoftwareAuthenticator stands in for a phone's secure chip and fingerprint sensor: it makes the
same messages a real passkey would. PaymentApprover is Caravan's server side: it registers Dana's
passkey once, then asks her to approve one exact payment, linking the challenge to that payment.
"""

import base64
import hashlib
import json
import os
import secrets
from pathlib import Path
from typing import Any

import cbor2
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from webauthn import verify_authentication_response, verify_registration_response
from webauthn.helpers.exceptions import (
    InvalidAuthenticationResponse,
    InvalidAuthenticatorDataStructure,
    InvalidJSONStructure,
)

RP_ID = "caravan.example"  # the "relying party": Caravan's payment site
ORIGIN = "https://pay.caravan.example"


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64url(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class SoftwareAuthenticator:
    """A passkey in a file. The private key never leaves it; it only signs challenges."""

    def __init__(self, path: Path) -> None:
        self.path = path
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.key = serialization.load_pem_private_key(saved["key"].encode(), password=None)
            self.credential_id = unb64url(saved["credential_id"])
            self.sign_count = saved["sign_count"]
        else:
            self.key = ec.generate_private_key(ec.SECP256R1())
            self.credential_id = secrets.token_bytes(16)
            self.sign_count = 0

    def _save(self) -> None:
        pem = self.key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        saved = {
            "key": pem.decode(),
            "credential_id": b64url(self.credential_id),
            "sign_count": self.sign_count,
        }
        self.path.write_text(json.dumps(saved), encoding="utf-8")

    def _client_data(self, kind: str, challenge: bytes) -> bytes:
        data = {
            "type": kind,
            "challenge": b64url(challenge),
            "origin": ORIGIN,
            "crossOrigin": False,
        }
        return json.dumps(data).encode()

    def _auth_data(self, flags: int, extra: bytes = b"") -> bytes:
        rp_id_hash = hashlib.sha256(RP_ID.encode()).digest()
        return rp_id_hash + bytes([flags]) + self.sign_count.to_bytes(4, "big") + extra

    def register(self, challenge: bytes) -> dict[str, Any]:
        """Create the passkey: answer with the public key (COSE format) and attestation "none"."""
        numbers = self.key.public_key().public_numbers()
        cose_key = cbor2.dumps({
            1: 2,  # key type: EC2
            3: -7,  # algorithm: ES256
            -1: 1,  # curve: P-256
            -2: numbers.x.to_bytes(32, "big"),
            -3: numbers.y.to_bytes(32, "big"),
        })
        attested = bytes(16) + len(self.credential_id).to_bytes(2, "big") + self.credential_id
        auth_data = self._auth_data(0x45, attested + cose_key)  # user present + verified + key
        attestation = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth_data})
        self._save()
        return {
            "id": b64url(self.credential_id),
            "rawId": b64url(self.credential_id),
            "type": "public-key",
            "response": {
                "clientDataJSON": b64url(self._client_data("webauthn.create", challenge)),
                "attestationObject": b64url(attestation),
            },
        }

    def approve(self, challenge: bytes, fingerprint_ok: bool = True) -> dict[str, Any]:
        """Sign the challenge. Without a matching fingerprint, the 'verified' flag stays off."""
        self.sign_count += 1
        auth_data = self._auth_data(0x05 if fingerprint_ok else 0x01)
        client_data = self._client_data("webauthn.get", challenge)
        signed = auth_data + hashlib.sha256(client_data).digest()
        signature = self.key.sign(signed, ec.ECDSA(hashes.SHA256()))
        self._save()
        return {
            "id": b64url(self.credential_id),
            "rawId": b64url(self.credential_id),
            "type": "public-key",
            "response": {
                "clientDataJSON": b64url(client_data),
                "authenticatorData": b64url(auth_data),
                "signature": b64url(signature),
            },
        }


class ApprovalError(RuntimeError):
    """The payment was not approved: no passkey, wrong payment, no fingerprint, or a replay."""


class PaymentApprover:
    """Caravan's server: one registered passkey per user, one pending challenge per payment."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.state: dict[str, Any] = (
            json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"pending": {}}
        )

    def _save(self) -> None:
        self.path.write_text(json.dumps(self.state, indent=2), encoding="utf-8")

    def start_registration(self) -> bytes:
        challenge = os.urandom(32)
        self.state["registration"] = b64url(challenge)
        self._save()
        return challenge

    def finish_registration(self, credential: dict[str, Any]) -> None:
        verified = verify_registration_response(
            credential=credential,
            expected_challenge=unb64url(self.state.pop("registration")),
            expected_rp_id=RP_ID,
            expected_origin=ORIGIN,
            require_user_verification=True,
        )
        self.state["passkey"] = {
            "credential_id": b64url(verified.credential_id),
            "public_key": b64url(verified.credential_public_key),
            "sign_count": verified.sign_count,
        }
        self._save()

    def start_approval(self, payment_hash: str) -> bytes:
        """The challenge is random *and* names the payment, so a yes can't be moved elsewhere."""
        if "passkey" not in self.state:
            raise ApprovalError("no passkey registered yet")
        nonce = os.urandom(16)
        self.state["pending"][payment_hash] = b64url(nonce)
        self._save()
        return hashlib.sha256(nonce + payment_hash.encode()).digest()

    def finish_approval(self, payment_hash: str, credential: dict[str, Any]) -> int:
        nonce = self.state["pending"].pop(payment_hash, None)
        self._save()
        if nonce is None:
            raise ApprovalError("no approval is waiting for this payment (already used?)")
        passkey = self.state["passkey"]
        try:
            verified = verify_authentication_response(
                credential=credential,
                expected_challenge=hashlib.sha256(unb64url(nonce) + payment_hash.encode()).digest(),
                expected_rp_id=RP_ID,
                expected_origin=ORIGIN,
                credential_public_key=unb64url(passkey["public_key"]),
                credential_current_sign_count=passkey["sign_count"],
                require_user_verification=True,
            )
        except (
            InvalidAuthenticationResponse, InvalidAuthenticatorDataStructure, InvalidJSONStructure
        ) as error:
            raise ApprovalError(f"WebAuthn check failed: {error}") from None
        passkey["sign_count"] = verified.new_sign_count
        self._save()
        return verified.new_sign_count
