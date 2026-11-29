"""The sovereign inference engine: pinned model weights and a hardened, air-gapped model server.

Weights are pinned by digest, like a lock file for packages: if a model file is swapped or
changed, verification fails before any agent uses it. The hardening check reads compose.yaml
and makes sure the private model server has no way out and no way in from outside.
"""

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel

KV_TYPES = {"f16": 2.0, "q8_0": 1.0, "q4_0": 0.5}  # bytes per value in the KV cache


class PinnedModel(BaseModel):
    name: str
    digest: str
    size: int
    format: str
    family: str
    parameter_size: str
    quantization_level: str

    def bits_per_weight(self) -> float | None:
        """Roughly how many bits each weight uses on disk (16 before quantization)."""
        units = {"M": 1e6, "B": 1e9}
        number, unit = self.parameter_size[:-1], self.parameter_size[-1:]
        if unit not in units:
            return None
        return self.size * 8 / (float(number) * units[unit])


def describe(client: Any, name: str) -> PinnedModel:
    """Read a model's digest and details from the model server's own list."""
    for model in client.list().models:
        if model.model == name:
            details = model.details
            return PinnedModel(
                name=name,
                digest=model.digest,
                size=model.size,
                format=details.format,
                family=details.family,
                parameter_size=details.parameter_size,
                quantization_level=details.quantization_level,
            )
    raise KeyError(f"{name} is not on this model server")


def pin(client: Any, names: list[str], path: Path) -> list[PinnedModel]:
    pinned = [describe(client, name) for name in names]
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {model.name: model.model_dump(exclude={"name"}) for model in pinned}
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return pinned


def verify(client: Any, path: Path) -> list[str]:
    """Compare the server's models with the pins. An empty list means every weight matches."""
    pins = json.loads(path.read_text(encoding="utf-8"))
    problems = []
    for name, pinned in pins.items():
        try:
            current = describe(client, name)
        except KeyError:
            problems.append(f"{name}: missing from the model server")
            continue
        if current.digest != pinned["digest"]:
            was, now = pinned["digest"][:12], current.digest[:12]
            problems.append(f"{name}: digest changed ({was} -> {now})")
    return problems


def hardening_problems(compose: dict, service: str) -> list[str]:
    """Check a Compose service is a sealed, private model server."""
    spec = compose["services"][service]
    networks = compose.get("networks", {})
    problems = []
    attached = spec.get("networks", ["default"])
    for network in attached:
        if not networks.get(network, {}).get("internal"):
            problems.append(f"network {network} has a way out (not internal)")
    if spec.get("ports"):
        problems.append("ports are published to the host")
    env = spec.get("environment", {})
    kv_type = env.get("OLLAMA_KV_CACHE_TYPE", "f16")
    if kv_type not in KV_TYPES:
        problems.append(f"unknown KV cache type {kv_type}")
    if kv_type != "f16" and env.get("OLLAMA_FLASH_ATTENTION") != "1":
        problems.append("a quantized KV cache needs OLLAMA_FLASH_ATTENTION=1")
    return problems
