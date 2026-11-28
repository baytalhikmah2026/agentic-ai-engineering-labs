"""How HQ connects to other agents: plain HTTP as before, or mutual TLS plus an OAuth token.

For an https:// address HQ shows its client certificate, checks the partner's certificate
against the federation CA, and sends a bearer token from the identity provider. Tokens are
cached until shortly before they expire, and never sent over plain http://.
"""

import json
import ssl
import time
from pathlib import Path

import httpx

from sovereign_hq.core.settings import get_settings
from sovereign_hq.federation.oauth import TOKEN_PATH
from sovereign_hq.sovereign.egress import EgressLog, GuardedTransport, KillSwitch, load_policy

_tokens: dict[str, tuple[str, float]] = {}  # token URL -> (access token, expiry time)


def pki_dir() -> Path:
    return get_settings().federation_dir / "pki"


def credentials_file() -> Path:
    return get_settings().federation_dir / "oauth" / "credentials.json"


def tls_context(client_cert: bool = True) -> ssl.SSLContext:
    """Trust only the federation CA; show our client certificate when asked."""
    folder = pki_dir()
    context = ssl.create_default_context(cafile=folder / "ca.crt")
    if client_cert:
        context.load_cert_chain(folder / "client.crt", folder / "client.key")
    return context


def access_token(context: ssl.SSLContext) -> str | None:
    """A cached token from the IdP for our stored client credentials, or None without any."""
    if not credentials_file().exists():
        return None
    creds = json.loads(credentials_file().read_text(encoding="utf-8"))
    url = get_settings().a2a_idp_url.rstrip("/") + TOKEN_PATH
    cached = _tokens.get(url)
    if cached and cached[1] > time.time() + 30:
        return cached[0]
    response = httpx.post(
        url,
        data={"grant_type": "client_credentials", "scope": " ".join(creds["scopes"])},
        auth=(creds["client_id"], creds["client_secret"]),
        verify=context,
    )
    response.raise_for_status()
    body = response.json()
    _tokens[url] = (body["access_token"], time.time() + body["expires_in"])
    return body["access_token"]


def guarded(inner: httpx.AsyncBaseTransport) -> GuardedTransport:
    """Every connection passes the egress guard (Lab 91) on its way out."""
    settings = get_settings()
    policy = load_policy(settings.egress_policy_file)
    switch = KillSwitch(settings.sovereign_dir / "killswitch.json")
    return GuardedTransport(policy, EgressLog(settings.egress_log), inner, switch)


def make_client(url: str, timeout: float) -> httpx.AsyncClient:
    """An HTTP client for this agent address: secure for https://, plain otherwise."""
    if not url.startswith("https://"):
        return httpx.AsyncClient(timeout=timeout, transport=guarded(httpx.AsyncHTTPTransport()))
    context = tls_context()
    token = access_token(context)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    transport = guarded(httpx.AsyncHTTPTransport(verify=context))
    return httpx.AsyncClient(timeout=timeout, headers=headers, transport=transport)
