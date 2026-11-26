"""OAuth 2.0 client credentials: an identity provider for agents, and partners that check tokens.

An agent proves who it is to the federation's identity provider (IdP) with its client ID and
secret, and gets a short-lived access token: a signed JWT that says who it is and what it may
do (its scopes). Partners accept a request only with a valid token, and each kind of request
needs its own scope: agent:negotiate for PROBEs and contracts, agent:execute for running work.
"""

import base64
import hashlib
import json
import secrets
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.authentication import (
    AuthCredentials,
    AuthenticationBackend,
    AuthenticationError,
    SimpleUser,
)
from starlette.requests import HTTPConnection

from sovereign_hq.federation.card import JWKS_PATH
from sovereign_hq.federation.keys import jwks, key_id

AUDIENCE = "caravan-federation"
TOKEN_PATH = "/oauth/token"
TOKEN_SECONDS = 600
SCOPES = {"agent:negotiate", "agent:execute", "agent:claims"}


def hash_secret(secret: str, salt: bytes) -> str:
    """A slow, salted hash (scrypt), so a stolen client list doesn't reveal any secret."""
    return hashlib.scrypt(secret.encode(), salt=salt, n=2**14, r=8, p=1).hex()


class ClientRegistry:
    """The IdP's list of agents: client ID, salted secret hash, allowed scopes."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.clients: dict[str, dict[str, Any]] = {}
        self.load()

    def load(self) -> None:
        if self.path.exists():
            self.clients = json.loads(self.path.read_text(encoding="utf-8"))

    def register(self, client_id: str, scopes: list[str]) -> str:
        """Add or replace a client; return its new secret (shown once, never stored)."""
        unknown = set(scopes) - SCOPES
        if unknown:
            raise ValueError(f"unknown scopes: {', '.join(sorted(unknown))}")
        secret, salt = secrets.token_urlsafe(32), secrets.token_bytes(16)
        self.clients[client_id] = {
            "salt": salt.hex(),
            "hash": hash_secret(secret, salt),
            "scopes": sorted(scopes),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.clients, indent=2), encoding="utf-8")
        return secret

    def check(self, client_id: str, secret: str) -> list[str] | None:
        """The client's scopes if the secret is right, otherwise None."""
        self.load()  # a client registered while the IdP runs counts at once
        client = self.clients.get(client_id)
        if client is None:
            return None
        expected = hash_secret(secret, bytes.fromhex(client["salt"]))
        return client["scopes"] if secrets.compare_digest(expected, client["hash"]) else None


def issue_token(key: Ed25519PrivateKey, issuer: str, client_id: str, scopes: list[str]) -> str:
    now = int(time.time())
    claims = {
        "iss": issuer,
        "sub": client_id,
        "aud": AUDIENCE,
        "scope": " ".join(scopes),
        "iat": now,
        "exp": now + TOKEN_SECONDS,
        "jti": secrets.token_hex(8),
    }
    return jwt.encode(claims, key, algorithm="EdDSA", headers={"kid": key_id(key.public_key())})


def verify_token(token: str, key: Ed25519PublicKey, issuer: str) -> dict[str, Any]:
    """Signature, issuer, audience and expiry; raises jwt.InvalidTokenError otherwise."""
    return jwt.decode(token, key, algorithms=["EdDSA"], audience=AUDIENCE, issuer=issuer)


def idp_app(registry: ClientRegistry, key: Ed25519PrivateKey, issuer: str) -> FastAPI:
    """The token endpoint (client credentials grant, RFC 6749 section 4.4) and the IdP's keys."""
    app = FastAPI(title="Caravan Federation identity provider")
    published = jwks(key.public_key())
    app.add_api_route(JWKS_PATH, lambda: published, methods=["GET"])

    @app.post(TOKEN_PATH)
    async def token(request: Request) -> JSONResponse:
        fields = parse_qs((await request.body()).decode())
        form = {name: values[0] for name, values in fields.items()}
        if form.get("grant_type") != "client_credentials":
            return JSONResponse({"error": "unsupported_grant_type"}, status_code=400)
        try:
            kind, encoded = request.headers.get("authorization", "").split(" ", 1)
            client_id, secret = base64.b64decode(encoded).decode().split(":", 1)
        except ValueError:
            return JSONResponse({"error": "invalid_client"}, status_code=401)
        allowed = registry.check(client_id, secret) if kind == "Basic" else None
        if allowed is None:
            return JSONResponse({"error": "invalid_client"}, status_code=401)
        wanted = form.get("scope", " ".join(allowed)).split()
        if not set(wanted) <= set(allowed):
            return JSONResponse({"error": "invalid_scope"}, status_code=400)
        access = issue_token(key, issuer, client_id, wanted)
        body = {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": TOKEN_SECONDS,
            "scope": " ".join(wanted),
        }
        return JSONResponse(body)

    return app


class BearerAuth(AuthenticationBackend):
    """For partners: requests to protected paths need a valid token from the federation IdP."""

    def __init__(self, idp_key: Ed25519PublicKey, issuer: str, protected: set[str]) -> None:
        self.idp_key = idp_key
        self.issuer = issuer
        self.protected = protected

    async def authenticate(self, conn: HTTPConnection) -> tuple[AuthCredentials, SimpleUser] | None:
        if conn.url.path not in self.protected:
            return None  # the card and the keys stay public, so anyone can discover us
        kind, _, token = conn.headers.get("authorization", "").partition(" ")
        if kind != "Bearer" or not token:
            raise AuthenticationError("a bearer token from the federation IdP is required")
        try:
            claims = verify_token(token, self.idp_key, self.issuer)
        except jwt.InvalidTokenError as error:
            raise AuthenticationError(f"invalid token: {error}") from error
        return AuthCredentials(str(claims["scope"]).split()), SimpleUser(str(claims["sub"]))


def unauthorized(conn: HTTPConnection, error: AuthenticationError) -> JSONResponse:
    headers = {"WWW-Authenticate": 'Bearer realm="caravan-federation"'}
    return JSONResponse({"error": str(error)}, status_code=401, headers=headers)
