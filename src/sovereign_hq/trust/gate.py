"""The attestation gate: an init container; the agent starts only after attestation passes.

Run: python -m sovereign_hq.trust.gate   (settings from SHQ_ATTEST_URL and SHQ_TRUST_DIR)
"""

import os
import sys
from pathlib import Path

import httpx

from sovereign_hq.trust.attestation import Verdict, make_quote
from sovereign_hq.trust.enclave import Enclave
from sovereign_hq.trust.hardware import SimulatedCPU

WORKLOAD = Path(__file__).with_name("workload.py")


def run_gate(client: httpx.Client, trust_dir: Path, workload: Path = WORKLOAD) -> Verdict:
    """Challenge, quote, verify: the same three steps as `trust attest`, across the network."""
    enclave = Enclave(SimulatedCPU(trust_dir), "pricing", workload)
    nonce = client.post("/challenge").raise_for_status().json()["nonce"]
    print(f"Attestation gate: challenge {nonce[:8]}... received")
    print(f"Quote for '{enclave.name}' with measurement {enclave.measurement[:16]}...")
    reply = client.post("/attest", json=make_quote(enclave, nonce).model_dump())
    return Verdict.model_validate(reply.raise_for_status().json())


def main() -> int:
    url = os.environ.get("SHQ_ATTEST_URL", "http://attestation-service:8200")
    trust_dir = Path(os.environ.get("SHQ_TRUST_DIR", "/var/run/shq-cpu"))
    with httpx.Client(base_url=url, timeout=10) as client:
        verdict = run_gate(client, trust_dir)
    print(f"Verdict: {'TRUSTED' if verdict.ok else 'REJECTED'} ({'; '.join(verdict.reasons)})")
    return 0 if verdict.ok else 1


if __name__ == "__main__":
    sys.exit(main())
