"""Merchant keys from a published key set (JWKS), and cart checks that also stop replays."""

import json
import time
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from joserfc.jwk import ECKey, KeySet

from sovereign_hq.commerce.merchant import check_cart
from sovereign_hq.commerce.models import CartMandate
from sovereign_hq.commerce.signing import SignatureError, public_part

JWKS_PATH = "/.well-known/jwks.json"


def jwks_app(keys: dict[str, ECKey]) -> FastAPI:
    """The merchant's public key set: every public key with its key ID (kid). No private parts."""
    app = FastAPI(title="Merchant key set")
    published = {"keys": [{**public_part(key).as_dict(), "kid": kid} for kid, key in keys.items()]}

    @app.get(JWKS_PATH)
    def jwks() -> dict[str, Any]:
        return published

    return app


def fetch_key_set(client: httpx.Client, url: str) -> KeySet:
    """Download the key set once; the cart's kid header then picks the right key from it."""
    return KeySet.import_key_set(client.get(url).raise_for_status().json())


class CartVerifier:
    """Checks carts with the published keys, and remembers every signature ID (jti) it accepted."""

    def __init__(self, keys: KeySet, seen_file: Path) -> None:
        self.keys = keys
        self.seen_file = seen_file
        self.seen: dict[str, int] = (
            json.loads(seen_file.read_text(encoding="utf-8")) if seen_file.exists() else {}
        )

    def verify(self, cart: CartMandate, now: int | None = None) -> dict[str, Any]:
        claims = check_cart(cart, self.keys, now)
        if claims["jti"] in self.seen:
            raise SignatureError("replay: this cart signature was already used")
        now = now or int(time.time())
        self.seen = {jti: exp for jti, exp in self.seen.items() if exp > now}  # forget expired
        self.seen[claims["jti"]] = claims["exp"]
        self.seen_file.write_text(json.dumps(self.seen), encoding="utf-8")
        return claims
