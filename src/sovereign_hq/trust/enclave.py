"""An enclave on the simulated CPU: measured code, and data sealed to that code."""

import os
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from sovereign_hq.trust.hardware import SimulatedCPU, measure


class SealError(RuntimeError):
    """Sealed data could not be opened: other code, another CPU, or the data was changed."""


class Enclave:
    """A named piece of code whose fingerprint (measurement) decides which secrets it can open."""

    def __init__(self, cpu: SimulatedCPU, name: str, code_path: Path) -> None:
        self.cpu = cpu
        self.name = name
        self.code_path = code_path
        self.measurement = measure(code_path.read_bytes())

    def _seal_key(self) -> bytes:
        """A key that only this CPU can make, and only for code with this measurement."""
        info = b"seal:" + self.measurement.encode()
        hkdf = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info)
        return hkdf.derive(self.cpu.root_key)

    def seal(self, data: bytes) -> bytes:
        """Encrypt and lock: 12 random bytes (nonce), then the ciphertext with its 16-byte tag."""
        nonce = os.urandom(12)
        return nonce + AESGCM(self._seal_key()).encrypt(nonce, data, self.name.encode())

    def unseal(self, blob: bytes) -> bytes:
        try:
            return AESGCM(self._seal_key()).decrypt(blob[:12], blob[12:], self.name.encode())
        except (InvalidTag, ValueError):
            raise SealError(
                f"Enclave '{self.name}' cannot unseal this data: it was sealed by other code, "
                "on another CPU, or it was changed."
            ) from None
