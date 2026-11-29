from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from sovereign_hq.sovereign.models import describe, hardening_problems, pin, verify

COMPOSE = Path(__file__).resolve().parents[1] / "compose.yaml"


class FakeServer:
    """Answers list() like the Ollama client, from a dict of name -> digest."""

    def __init__(self, digests: dict[str, str]) -> None:
        self.digests = digests

    def list(self) -> SimpleNamespace:
        details = SimpleNamespace(
            format="gguf", family="qwen35", parameter_size="4.0B", quantization_level="Q4_K_M"
        )
        models = [
            SimpleNamespace(model=name, digest=digest, size=2_500_000_000, details=details)
            for name, digest in self.digests.items()
        ]
        return SimpleNamespace(models=models)


def test_pinned_weights_catch_a_swapped_model(tmp_path):
    server = FakeServer({"qwen3.5:4b": "a" * 64, "qwen3-embedding:0.6b": "b" * 64})
    lock = tmp_path / "models.lock.json"
    pin(server, ["qwen3.5:4b", "qwen3-embedding:0.6b"], lock)
    assert verify(server, lock) == []
    assert describe(server, "qwen3.5:4b").bits_per_weight() == pytest.approx(5.0)
    swapped = FakeServer({"qwen3.5:4b": "c" * 64})
    assert verify(swapped, lock) == [
        "qwen3.5:4b: digest changed (aaaaaaaaaaaa -> cccccccccccc)",
        "qwen3-embedding:0.6b: missing from the model server",
    ]


def test_the_private_model_server_is_sealed_and_ready_for_many_agents():
    compose = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    assert hardening_problems(compose, "ollama-private") == []
    assert "network default has a way out (not internal)" in hardening_problems(compose, "ollama")
    assert "ports are published to the host" in hardening_problems(compose, "ollama")
    leaky = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    del leaky["services"]["ollama-private"]["environment"]["OLLAMA_FLASH_ATTENTION"]
    assert hardening_problems(leaky, "ollama-private") == [
        "a quantized KV cache needs OLLAMA_FLASH_ATTENTION=1"
    ]
