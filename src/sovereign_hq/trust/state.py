"""Rollback protection: sealed state that refuses an older, perfectly valid copy of itself.

The idea behind CRISP and similar designs: every save gets a version number from a monotonic
counter in the hardware, and a load accepts only the version the counter shows right now.
"""

import json
from pathlib import Path
from typing import Any

from sovereign_hq.trust.enclave import Enclave


class RollbackError(RuntimeError):
    """The sealed state is genuine but old: someone put back an earlier copy."""


class SealedState:
    """One piece of enclave state on disk, sealed and versioned by a hardware counter."""

    def __init__(self, enclave: Enclave, name: str, path: Path) -> None:
        self.enclave = enclave
        self.name = name
        self.path = path

    def save(self, data: dict[str, Any]) -> int:
        """Count up first, then write: a crash in between leaves refused state, never old state."""
        version = self.enclave.cpu.increment(self.name)
        record = json.dumps({"version": version, "data": data}).encode()
        self.path.write_bytes(self.enclave.seal(record))
        return version

    def load(self) -> dict[str, Any]:
        record = json.loads(self.enclave.unseal(self.path.read_bytes()))
        current = self.enclave.cpu.counter(self.name)
        if record["version"] != current:
            raise RollbackError(
                f"'{self.name}' is version {record['version']}, but the chip's counter is at "
                f"{current}: an older copy was put back."
            )
        return record["data"]
