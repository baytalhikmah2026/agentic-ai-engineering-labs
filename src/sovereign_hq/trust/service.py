"""The attestation service: our small version of a Confidential Containers "Trustee" verifier."""

import os
from pathlib import Path

from fastapi import FastAPI

from sovereign_hq.trust.attestation import Quote, TrustPolicy, Verdict, Verifier


def create_app(policy: TrustPolicy) -> FastAPI:
    """One verifier behind two endpoints: ask for a challenge, then send the signed quote."""
    app = FastAPI(title="Sovereign HQ attestation service")
    verifier = Verifier(policy)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/challenge")
    def challenge() -> dict[str, str]:
        return {"nonce": verifier.challenge()}

    @app.post("/attest")
    def attest(quote: Quote) -> Verdict:
        return verifier.verify(quote)

    return app


def app_from_env() -> FastAPI:
    """For uvicorn --factory: the policy file comes from SHQ_POLICY (a ConfigMap in Kubernetes)."""
    return create_app(TrustPolicy.load(Path(os.environ.get("SHQ_POLICY", "/etc/shq/policy.yaml"))))
