"""The attestation service: our small version of a Confidential Containers "Trustee" verifier."""

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException

from sovereign_hq.trust.attestation import Quote, TrustPolicy, Verdict, Verifier
from sovereign_hq.trust.broker import KeyBroker, KeyRefused, KeyRequest, WrappedSecret


def create_app(policy: TrustPolicy, vault_dir: Path | None = None) -> FastAPI:
    """One verifier: ask for a challenge, send the signed quote, and (with a vault) ask for keys."""
    app = FastAPI(title="Sovereign HQ attestation service")
    verifier = Verifier(policy)
    broker = KeyBroker(verifier, vault_dir) if vault_dir else None

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/challenge")
    def challenge() -> dict[str, str]:
        return {"nonce": verifier.challenge()}

    @app.post("/attest")
    def attest(quote: Quote) -> Verdict:
        return verifier.verify(quote)

    @app.post("/key")
    def key(request: KeyRequest) -> WrappedSecret:
        if broker is None:
            raise HTTPException(status_code=404, detail="This service has no key broker.")
        try:
            return broker.release(request)
        except KeyRefused as refused:
            raise HTTPException(status_code=403, detail=refused.reasons) from None

    return app


def app_from_env() -> FastAPI:
    """For uvicorn --factory: the policy from SHQ_POLICY, the vault (optional) from SHQ_VAULT."""
    policy = TrustPolicy.load(Path(os.environ.get("SHQ_POLICY", "/etc/shq/policy.yaml")))
    vault = os.environ.get("SHQ_VAULT")
    return create_app(policy, Path(vault) if vault else None)
