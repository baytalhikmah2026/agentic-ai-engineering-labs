"""Keys and signatures for AP2 mandates: compact JWS (ES256, P-256 keys) over canonical JSON."""

import base64
import hashlib
import json
from pathlib import Path

from joserfc import jws
from joserfc.errors import JoseError
from joserfc.jwk import ECKey
from pydantic import BaseModel


class SignatureError(ValueError):
    """A signed mandate is not genuine, not complete, or not the kind we expected."""


def party_key(folder: Path, party: str) -> ECKey:
    """A person's or agent's private key: made once, then reused (<folder>/<party>.jwk.json)."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{party}.jwk.json"
    if not path.exists():
        key = ECKey.generate_key("P-256")
        path.write_text(json.dumps(key.as_dict(private=True)), encoding="utf-8")
    return ECKey.import_key(json.loads(path.read_text(encoding="utf-8")))


def public_part(key: ECKey) -> ECKey:
    """Only the public half: what we share so others can check our signatures."""
    return ECKey.import_key(key.as_dict(private=False))


def canonical(model: BaseModel) -> bytes:
    """One exact byte form: keys sorted, no spaces, so signer and checker see the same bytes."""
    data = model.model_dump(mode="json")
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def mandate_hash(model: BaseModel) -> str:
    """SHA-256 of the canonical form, base64url without padding (the usual JOSE style)."""
    digest = hashlib.sha256(canonical(model)).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def sign(model: BaseModel, key: ECKey, signer: str, typ: str) -> str:
    """Sign the mandate. The header names the signer (kid) and the kind of mandate (typ)."""
    header = {"alg": "ES256", "kid": signer, "typ": typ}
    return jws.serialize_compact(header, canonical(model), key)


def verify[M: BaseModel](token: str, key: ECKey, model: type[M], typ: str) -> M:
    """Check the signature and the kind, then rebuild the mandate from the signed bytes only."""
    try:
        signed = jws.deserialize_compact(token, key, algorithms=["ES256"])
    except (JoseError, ValueError):
        raise SignatureError("signature: not signed by this key, or changed since") from None
    if signed.headers().get("typ") != typ:
        raise SignatureError(f"type: expected a {typ}, got {signed.headers().get('typ')}")
    return model.model_validate_json(signed.payload)
