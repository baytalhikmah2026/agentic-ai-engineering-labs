"""The agent's digital twin identity: a selective-disclosure credential (SD-JWT) from a wallet.

A person's wallet issuer signs a credential saying "this agent acts for Layla Haddad, with this
mandate". Each personal claim is hidden behind a salted hash, so the agent can later show only
the claims a verifier asks for. The agent proves it holds the credential with a key that never
leaves its secure element (a key-binding JWT over the verifier's fresh nonce).
"""

import base64
import hashlib
import json
import os
import time
from datetime import date
from pathlib import Path

from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import ECKey
from pydantic import BaseModel

VCT = "https://caravan.example/credentials/agent-twin"
ALG = "ES256"


class IdentityError(ValueError):
    """A credential or presentation that isn't genuine, complete or meant for us."""


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def b64decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def make_disclosure(name: str, value: object) -> str:
    """[salt, claim name, value] as base64url JSON. The salt makes the hash unguessable."""
    return b64url(json.dumps([b64url(os.urandom(16)), name, value]).encode())


def digest(disclosure: str) -> str:
    return b64url(hashlib.sha256(disclosure.encode("ascii")).digest())


def wallet_key(path: Path) -> ECKey:
    """An ES256 key made once and kept in a file (the issuer's signing key)."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        key = ECKey.generate_key("P-256")
        path.write_text(json.dumps(key.as_dict(private=True)), encoding="utf-8")
    return ECKey.import_key(json.loads(path.read_text(encoding="utf-8")))


class SecureElement:
    """Stands in for an eSIM's secure element: it signs, and it never hands out its private key."""

    def __init__(self, path: Path) -> None:
        self._key = wallet_key(path)

    def public_jwk(self) -> dict:
        return self._key.as_dict(private=False)

    def sign_jwt(self, header: dict, claims: dict) -> str:
        return jwt.encode(header, claims, self._key, algorithms=[ALG])


def issue_credential(
    issuer_key: ECKey,
    issuer: str,
    holder_jwk: dict,
    visible: dict,
    selective: dict,
    days: int = 365,
) -> str:
    """Sign an SD-JWT: visible claims in clear, selective claims as hashes plus disclosures."""
    disclosures = [make_disclosure(name, value) for name, value in selective.items()]
    now = int(time.time())
    claims = {
        "iss": issuer,
        "vct": VCT,
        "iat": now,
        "exp": now + days * 86400,
        "cnf": {"jwk": holder_jwk},
        "_sd_alg": "sha-256",
        "_sd": sorted(digest(d) for d in disclosures),
        **visible,
    }
    signed = jwt.encode({"alg": ALG, "typ": "dc+sd-jwt"}, claims, issuer_key, algorithms=[ALG])
    return "~".join([signed, *disclosures]) + "~"


def split(sd_jwt: str) -> tuple[str, list[str], str]:
    """Issuer JWT, disclosures, and the key-binding JWT (empty if there is none)."""
    parts = sd_jwt.split("~")
    return parts[0], [p for p in parts[1:-1] if p], parts[-1]


def read_disclosure(disclosure: str) -> tuple[str, object]:
    _salt, name, value = json.loads(b64decode(disclosure))
    return name, value


class PresentationRequest(BaseModel):
    """What a verifier asks for, in the spirit of OpenID4VP: which claims, for whom, which nonce."""

    verifier: str
    nonce: str
    claims: list[str]
    purpose: str


def new_request(verifier: str, claims: list[str], purpose: str) -> PresentationRequest:
    return PresentationRequest(
        verifier=verifier, nonce=b64url(os.urandom(16)), claims=claims, purpose=purpose
    )


def present(sd_jwt: str, request: PresentationRequest, element: SecureElement) -> str:
    """The holder keeps only the requested disclosures and signs a key-binding JWT."""
    issuer_jwt, disclosures, _ = split(sd_jwt)
    shown = [d for d in disclosures if read_disclosure(d)[0] in request.claims]
    without_kb = "~".join([issuer_jwt, *shown]) + "~"
    binding = {
        "iat": int(time.time()),
        "aud": request.verifier,
        "nonce": request.nonce,
        "sd_hash": b64url(hashlib.sha256(without_kb.encode("ascii")).digest()),
    }
    return without_kb + element.sign_jwt({"alg": ALG, "typ": "kb+jwt"}, binding)


def verify_presentation(
    presentation: str, issuer_public: ECKey, request: PresentationRequest
) -> dict:
    """Check the issuer's signature, every disclosure, and the holder's key binding."""
    issuer_jwt, disclosures, kb_jwt = split(presentation)
    try:
        token = jwt.decode(issuer_jwt, issuer_public, algorithms=[ALG])
    except (JoseError, ValueError):
        raise IdentityError("the credential is not signed by the wallet issuer") from None
    claims = token.claims
    if token.header.get("typ") != "dc+sd-jwt" or claims.get("vct") != VCT:
        raise IdentityError("this is not an agent-twin credential")
    if claims["exp"] < time.time():
        raise IdentityError("the credential has expired")
    revealed = {}
    for disclosure in disclosures:
        if digest(disclosure) not in claims["_sd"]:
            raise IdentityError("a disclosure does not belong to this credential")
        name, value = read_disclosure(disclosure)
        revealed[name] = value
    if not kb_jwt:
        raise IdentityError("no key binding: anyone could replay this credential")
    holder = ECKey.import_key(claims["cnf"]["jwk"])
    try:
        binding = jwt.decode(kb_jwt, holder, algorithms=[ALG])
    except (JoseError, ValueError):
        raise IdentityError("the key binding is not signed by the credential's holder") from None
    without_kb = presentation[: -len(kb_jwt)]
    expected_hash = b64url(hashlib.sha256(without_kb.encode("ascii")).digest())
    bound_to = (binding.claims.get("nonce"), binding.claims.get("aud"))
    if bound_to != (request.nonce, request.verifier):
        raise IdentityError("the key binding was made for another request (replay)")
    if binding.claims.get("sd_hash") != expected_hash:
        raise IdentityError("the disclosures were changed after the holder signed")
    visible = {k: v for k, v in claims.items() if k not in ("_sd", "_sd_alg", "cnf")}
    return {**visible, **revealed}


class MandateGate:
    """The mandate of authority: the agent may do only what its human allowed, up to a limit."""

    def __init__(self, mandate: dict) -> None:
        self.actions = set(mandate["actions"])
        self.max_eur = float(mandate["max_eur"])
        self.valid_until = date.fromisoformat(mandate["valid_until"])

    def check(self, action: str, amount_eur: float, today: date) -> str:
        """Return "" when allowed, otherwise the reason it isn't."""
        if today > self.valid_until:
            return f"the mandate ended on {self.valid_until}"
        if action not in self.actions:
            return f"{action} is not in the mandate ({', '.join(sorted(self.actions))})"
        if amount_eur > self.max_eur:
            return f"{amount_eur:.2f} EUR is above the mandate's limit of {self.max_eur:.2f} EUR"
        return ""
