"""A simulated CPU security chip: the hardware root of trust for Module 5.

This is a teaching simulator. Real enclaves (Intel SGX and TDX, AMD SEV-SNP) keep these keys
inside the processor, where no program can read them. Here they live in files in data/state/trust/.
"""

import hashlib
import secrets
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def measure(code: bytes) -> str:
    """The code's fingerprint: SHA-256 over its bytes (line endings made the same on every OS)."""
    return hashlib.sha256(code.replace(b"\r\n", b"\n")).hexdigest()


class SimulatedCPU:
    """The chip. Its secrets are made once, then stay the same, like fuses burnt at the factory."""

    def __init__(self, trust_dir: Path) -> None:
        self.trust_dir = trust_dir
        trust_dir.mkdir(parents=True, exist_ok=True)
        self.root_key = self._fuse("cpu_root.key")
        self.attestation_key = Ed25519PrivateKey.from_private_bytes(self._fuse("cpu_attest.key"))

    def platform_key(self) -> str:
        """The chip's public attestation key (hex): the part a verifier may know and pin."""
        return self.attestation_key.public_key().public_bytes_raw().hex()

    def counter(self, name: str) -> int:
        """A monotonic counter: a number the chip only ever lets go up (like a TPM NV counter)."""
        path = self.trust_dir / f"counter_{name}"
        return int(path.read_text(encoding="utf-8")) if path.exists() else 0

    def increment(self, name: str) -> int:
        value = self.counter(name) + 1
        (self.trust_dir / f"counter_{name}").write_text(str(value), encoding="utf-8")
        return value

    def _fuse(self, name: str) -> bytes:
        path = self.trust_dir / name
        if not path.exists():
            path.write_bytes(secrets.token_bytes(32))
        return path.read_bytes()
