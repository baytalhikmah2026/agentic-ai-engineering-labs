"""Measured boot: each start-up stage is measured into a register (PCR) before it runs.

The chip signs the final register value. An offline verifier replays the boot log, checks the
signature and compares every stage with the approved (golden) values, with no network at all.
Run: python -m sovereign_hq.trust.boot <boot_log.json> <golden.json> <policy.yaml>
"""

import hashlib
import json
import sys
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import BaseModel

from sovereign_hq.trust.attestation import TrustPolicy, Verdict
from sovereign_hq.trust.hardware import SimulatedCPU, measure

BOOT_DIR = Path("infra/trust/boot")
STAGES = {
    "firmware": BOOT_DIR / "firmware.txt",
    "bootloader": BOOT_DIR / "bootloader.txt",
    "kernel": BOOT_DIR / "kernel.txt",
    "initrd": BOOT_DIR / "initrd.txt",
    "agent": Path("src/sovereign_hq/trust/workload.py"),
}


class BootEvent(BaseModel):
    stage: str
    component: str
    digest: str


class BootLog(BaseModel):
    events: list[BootEvent]
    pcr: str
    platform_key: str
    signature: str


def extend(pcr: bytes, digest: str) -> bytes:
    """PCR extend: new = SHA-256(old + digest). Values can be added, never removed or reordered."""
    return hashlib.sha256(pcr + bytes.fromhex(digest)).digest()


def golden_values(stages: dict[str, Path] = STAGES) -> dict[str, str]:
    """The owner's approved measurements, made once on a trusted build machine."""
    return {stage: measure(path.read_bytes()) for stage, path in stages.items()}


def measured_boot(cpu: SimulatedCPU, stages: dict[str, Path] = STAGES) -> BootLog:
    pcr = bytes(32)  # every PCR starts at zero when the machine powers on
    events = []
    for stage, path in stages.items():
        digest = measure(path.read_bytes())  # measure first, then "run" the stage
        pcr = extend(pcr, digest)
        events.append(BootEvent(stage=stage, component=path.name, digest=digest))
    signature = cpu.attestation_key.sign(b"pcr:" + pcr).hex()
    return BootLog(
        events=events, pcr=pcr.hex(), platform_key=cpu.platform_key(), signature=signature
    )


def verify_offline(log: BootLog, golden: dict[str, str], policy: TrustPolicy) -> Verdict:
    reasons = []
    pcr = bytes(32)
    for event in log.events:
        pcr = extend(pcr, event.digest)
    if pcr.hex() != log.pcr:
        reasons.append(
            "log: replaying the events does not give the signed PCR (the log was edited)"
        )
    try:
        public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(log.platform_key))
        public.verify(bytes.fromhex(log.signature), b"pcr:" + bytes.fromhex(log.pcr))
    except (InvalidSignature, ValueError):
        reasons.append("signature: the PCR was not signed by this platform key")
    if log.platform_key not in policy.trusted_platforms:
        reasons.append("platform: not a trusted chip")
    seen = [event.stage for event in log.events]
    if seen != list(golden):
        reasons.append(f"stages: expected {list(golden)}, got {seen}")
    for event in log.events:
        if golden.get(event.stage) != event.digest:
            reasons.append(f"{event.stage}: {event.component} is not the approved version")
    return Verdict(ok=not reasons, reasons=reasons or ["all checks passed"])


def main(argv: list[str]) -> int:
    log_file, golden_file, policy_file = (Path(arg) for arg in argv)
    log = BootLog.model_validate_json(log_file.read_text(encoding="utf-8"))
    golden = json.loads(golden_file.read_text(encoding="utf-8"))
    verdict = verify_offline(log, golden, TrustPolicy.load(policy_file))
    print(f"Offline boot verification: {'TRUSTED' if verdict.ok else 'REJECTED'}")
    for reason in verdict.reasons:
        print(f"- {reason}")
    return 0 if verdict.ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
