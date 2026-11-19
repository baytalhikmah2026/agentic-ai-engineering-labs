"""A simulated confidential GPU, modelled on NVIDIA Hopper and Blackwell confidential computing.

A real GPU signs its evidence with a key fused into the chip, checked through NVIDIA's certificate
chain. Here the key lives in data/state/trust/gpu_attest.key.
"""

import hashlib
import json
import secrets
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import BaseModel


class GpuEvidence(BaseModel):
    """The GPU's own signed report: which GPU, which firmware, and in which mode it runs."""

    gpu_model: str
    architecture: str
    driver_version: str
    vbios_version: str
    cc_mode: str  # "on" when the GPU runs in confidential-computing mode
    debug: bool
    measurements_match: bool  # its firmware measurements equal the vendor's reference values
    nonce: str
    gpu_key: str
    signature: str = ""

    def body(self) -> bytes:
        return json.dumps(self.model_dump(exclude={"signature"}), sort_keys=True).encode()

    def digest(self) -> str:
        """Fingerprint of the whole report, signature included: what the CPU quote vouches for."""
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()


class SimulatedGPU:
    """One confidential GPU next to our simulated CPU."""

    def __init__(self, trust_dir: Path, model: str = "B200", arch: str = "blackwell") -> None:
        trust_dir.mkdir(parents=True, exist_ok=True)
        path = trust_dir / "gpu_attest.key"
        if not path.exists():
            path.write_bytes(secrets.token_bytes(32))
        self.key = Ed25519PrivateKey.from_private_bytes(path.read_bytes())
        self.gpu_model = model
        self.architecture = arch
        self.cc_mode = "on"
        self.debug = False

    def gpu_key(self) -> str:
        return self.key.public_key().public_bytes_raw().hex()

    def evidence(self, nonce: str) -> GpuEvidence:
        report = GpuEvidence(
            gpu_model=self.gpu_model,
            architecture=self.architecture,
            driver_version="580.95.05",
            vbios_version="97.00.9A.00.01",
            cc_mode=self.cc_mode,
            debug=self.debug,
            measurements_match=True,
            nonce=nonce,
            gpu_key=self.gpu_key(),
        )
        report.signature = self.key.sign(report.body()).hex()
        return report
