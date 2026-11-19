"""Stablecoin helpers: euros and cents agree, and a missing contract build is explained."""

import json

import pytest

from sovereign_hq.commerce.stablecoin import cents, euros, read_artifact


def test_euros_and_cents_round_like_a_till():
    assert cents(1775.00) == 177500
    assert cents(0.1 + 0.2) == 30  # 0.30000000000000004 in floating point
    assert cents(12.345) == 1235  # half up
    assert euros(177500) == "1775.00"
    assert euros(5) == "0.05"


def test_reading_the_contract_build(tmp_path):
    artifact = tmp_path / "TestEuro.json"
    with pytest.raises(FileNotFoundError, match="forge build"):
        read_artifact(artifact)
    abi = [{"type": "function", "name": "pay"}]
    artifact.write_text(json.dumps({"abi": abi, "bytecode": {"object": "0x6080"}}))
    assert read_artifact(artifact) == (abi, "0x6080")
