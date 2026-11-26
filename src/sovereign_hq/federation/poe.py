"""Proof of execution: a result that carries its own evidence of which code made it, from what.

The partner runs the cold-chain check inside its enclave (the Module 5 simulator) and returns
an AttestedResult: the result, a workload manifest (code measurement, input hash, contract,
nonce) and a quote from its chip. The quote's report_data seals the manifest and the result
together, so neither can be swapped. Caravan checks everything before it releases payment.
Results, manifests and quotes travel as JSON text, so both sides hash exactly the same bytes.
"""

import hashlib
import json
import random
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

from sovereign_hq.federation.coldchain import check_readings
from sovereign_hq.trust.attestation import Quote, Verifier, make_quote
from sovereign_hq.trust.enclave import Enclave

WORKLOAD = "coldchain"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def as_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


class WorkloadManifest(BaseModel):
    """What ran: which code, on which input, for which contract, answering which challenge."""

    workload: str
    code_measurement: str
    input_hash: str
    contract_fingerprint: str
    nonce: str
    started_at: str


class AttestedResult(BaseModel):
    """A zero-trust result: the answer plus everything needed to check where it came from."""

    result_json: str
    manifest_json: str
    quote_json: str

    def result(self) -> dict:
        return json.loads(self.result_json)

    def manifest(self) -> WorkloadManifest:
        return WorkloadManifest.model_validate_json(self.manifest_json)

    def quote(self) -> Quote:
        return Quote.model_validate_json(self.quote_json)


def binding(manifest_json: str, result_json: str) -> str:
    """The 64 hex characters the quote vouches for: manifest and result, sealed together."""
    return sha(sha(manifest_json) + sha(result_json))


def simulated_logger(seed: str, hours: int) -> list[dict]:
    """A truck's temperature logger: a reading every 30 minutes, the doors open once at loading."""
    rng = random.Random(seed)
    readings = []
    for minute in range(0, hours * 60 + 1, 30):
        celsius = 8.9 if minute == 90 else round(5.0 + rng.uniform(-1.5, 1.5), 1)
        readings.append({"minute": minute, "celsius": celsius})
    return readings


def run_attested(
    enclave: Enclave, readings: list[dict], contract_fingerprint: str, nonce: str
) -> AttestedResult:
    """The partner's side: run the check inside the enclave and have the chip sign for it."""
    manifest = WorkloadManifest(
        workload=WORKLOAD,
        code_measurement=enclave.measurement,
        input_hash=sha(as_json(readings)),
        contract_fingerprint=contract_fingerprint,
        nonce=nonce,
        started_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )
    manifest_json = manifest.model_dump_json()
    result_json = as_json(check_readings(readings))
    quote = make_quote(enclave, nonce, report_data=binding(manifest_json, result_json))
    return AttestedResult(
        result_json=result_json, manifest_json=manifest_json, quote_json=quote.model_dump_json()
    )


def check_proof(
    proof: AttestedResult, verifier: Verifier, contract_fingerprint: str, nonce: str
) -> list[str]:
    """Caravan's verification gateway; an empty list means the result can be trusted."""
    quote, manifest = proof.quote(), proof.manifest()
    problems = [r for r in verifier.verify(quote).reasons if r != "all checks passed"]
    if manifest.code_measurement != quote.measurement or manifest.workload != quote.enclave:
        problems.append("the manifest names other code than the quote")
    if manifest.contract_fingerprint != contract_fingerprint:
        problems.append("the work was done for another contract")
    if manifest.nonce != nonce or quote.nonce != nonce:
        problems.append("the proof doesn't answer our challenge")
    if quote.report_data != binding(proof.manifest_json, proof.result_json):
        problems.append("the result or manifest doesn't match what the chip signed")
    return problems


class PlatformPins:
    """Trust on first use: remember each partner's chip key, and expect the same one next time."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.pins: dict[str, str] = (
            json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        )

    def pin(self, url: str, platform_key: str) -> bool:
        """Remember the key the first time; True if it matches what we remembered."""
        known = self.pins.setdefault(url, platform_key)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.pins, indent=2), encoding="utf-8")
        return known == platform_key
