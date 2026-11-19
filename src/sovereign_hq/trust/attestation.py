"""Remote attestation: the chip signs a quote about an enclave, and a verifier checks it."""

import json
import secrets
import time
from pathlib import Path
from typing import Self

import yaml
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import BaseModel, Field

from sovereign_hq.trust.enclave import Enclave
from sovereign_hq.trust.gpu import GpuEvidence


class Quote(BaseModel):
    """What the chip vouches for: which code runs, answering which challenge, on which chip."""

    enclave: str
    measurement: str
    nonce: str
    report_data: str = ""  # up to 64 hex characters the enclave ties to the quote
    platform_key: str
    issued_at: float
    signature: str = ""

    def body(self) -> bytes:
        """The exact bytes that are signed: every field except the signature, in a fixed order."""
        return json.dumps(self.model_dump(exclude={"signature"}), sort_keys=True).encode()


def make_quote(enclave: Enclave, nonce: str, report_data: str = "") -> Quote:
    """The chip measures the enclave and signs the result with its attestation key."""
    cpu = enclave.cpu
    quote = Quote(
        enclave=enclave.name,
        measurement=enclave.measurement,
        nonce=nonce,
        report_data=report_data,
        platform_key=cpu.platform_key(),
        issued_at=time.time(),
    )
    quote.signature = cpu.attestation_key.sign(quote.body()).hex()
    return quote


class TrustPolicy(BaseModel):
    """The verifier's rules: which chips and code it accepts, and how fresh a quote must be."""

    trusted_platforms: list[str] = Field(default_factory=list)
    allowed_measurements: dict[str, list[str]] = Field(default_factory=dict)
    max_age_s: float = Field(default=60, gt=0, le=3600)
    trusted_gpus: list[str] = Field(default_factory=list)
    gpu_architectures: list[str] = Field(default_factory=lambda: ["hopper", "blackwell"])
    release_rules: dict[str, list[str]] = Field(default_factory=dict)  # secret -> enclaves

    @classmethod
    def load(cls, path: Path) -> Self:
        if not path.exists():
            return cls()
        return cls.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})

    def save(self, path: Path) -> None:
        path.write_text(yaml.safe_dump(self.model_dump(), sort_keys=False), encoding="utf-8")


class Verdict(BaseModel):
    ok: bool
    reasons: list[str]


class Verifier:
    """Hands out one-time challenges and checks quotes against the policy."""

    def __init__(self, policy: TrustPolicy) -> None:
        self.policy = policy
        self._nonces: dict[str, float] = {}

    def challenge(self) -> str:
        """A fresh random nonce. Each one is accepted once, within max_age_s."""
        nonce = secrets.token_hex(16)
        self._nonces[nonce] = time.time()
        return nonce

    def verify(self, quote: Quote) -> Verdict:
        reasons = []
        try:
            public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(quote.platform_key))
            public.verify(bytes.fromhex(quote.signature), quote.body())
        except (InvalidSignature, ValueError):
            reasons.append("signature: the quote was not signed by this platform key")
        if quote.platform_key not in self.policy.trusted_platforms:
            reasons.append("platform: not a trusted chip")
        if quote.measurement not in self.policy.allowed_measurements.get(quote.enclave, []):
            reasons.append(f"measurement: not on the allow-list for '{quote.enclave}'")
        issued = self._nonces.pop(quote.nonce, None)
        if issued is None:
            reasons.append("nonce: unknown or already used (a replay?)")
        elif time.time() - issued > self.policy.max_age_s:
            reasons.append("nonce: too old")
        return Verdict(ok=not reasons, reasons=reasons or ["all checks passed"])

    def verify_composite(self, quote: Quote, gpu: GpuEvidence) -> Verdict:
        """CPU and GPU together: both genuine, same challenge, and the CPU quote binds the GPU."""
        reasons = [reason for reason in self.verify(quote).reasons if reason != "all checks passed"]
        try:
            public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(gpu.gpu_key))
            public.verify(bytes.fromhex(gpu.signature), gpu.body())
        except (InvalidSignature, ValueError):
            reasons.append("gpu signature: the report was not signed by this GPU key")
        if gpu.gpu_key not in self.policy.trusted_gpus:
            reasons.append("gpu: not a trusted GPU")
        if gpu.nonce != quote.nonce:
            reasons.append("gpu nonce: does not answer this challenge")
        if quote.report_data != gpu.digest():
            reasons.append("binding: the CPU quote does not vouch for this GPU report")
        if gpu.architecture not in self.policy.gpu_architectures:
            reasons.append(f"gpu: architecture '{gpu.architecture}' is not allowed")
        if gpu.cc_mode != "on":
            reasons.append("gpu: confidential-computing mode is off")
        if gpu.debug:
            reasons.append("gpu: debug mode is on")
        if not gpu.measurements_match:
            reasons.append("gpu: firmware measurements differ from the reference values")
        return Verdict(ok=not reasons, reasons=reasons or ["all checks passed"])
