"""Paying in a test stablecoin (tEUR) on a local Anvil chain. No real money, no public network.

Anvil starts with ten funded test accounts. We use the first as Caravan's agent wallet (it also
deploys and mints the token) and the second as NordFreight's wallet.
"""

import json
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from web3 import Web3

ARTIFACT = Path("infra/contracts/out/TestEuro.sol/TestEuro.json")


def cents(amount: float) -> int:
    """Euros to whole cents (tEUR has 2 decimals), rounding half up like a till."""
    return int((Decimal(str(amount)) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def euros(value: int) -> str:
    return f"{Decimal(value) / 100:.2f}"


def read_artifact(path: Path = ARTIFACT) -> tuple[list[dict[str, Any]], str]:
    """The contract's ABI (its list of functions) and bytecode, as written by forge build."""
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing: compile the contract with forge build first")
    artifact = json.loads(path.read_text(encoding="utf-8"))
    return artifact["abi"], artifact["bytecode"]["object"]


class TestEuroChain:
    """A thin, friendly wrapper around the TestEuro contract on Anvil."""

    def __init__(self, url: str, address: str | None = None) -> None:
        self.w3 = Web3(Web3.HTTPProvider(url))
        self.abi, self.bytecode = read_artifact()
        self.caravan, self.nordfreight = self.w3.eth.accounts[:2]
        self.token = self.w3.eth.contract(address=address, abi=self.abi) if address else None

    def deploy(self, supply_euros: float) -> str:
        """Deploy a fresh TestEuro and mint the supply to Caravan's wallet."""
        factory = self.w3.eth.contract(abi=self.abi, bytecode=self.bytecode)
        tx = factory.constructor().transact({"from": self.caravan})
        address = self.w3.eth.wait_for_transaction_receipt(tx)["contractAddress"]
        self.token = self.w3.eth.contract(address=address, abi=self.abi)
        mint = self.token.functions.mint(self.caravan, cents(supply_euros))
        self.w3.eth.wait_for_transaction_receipt(mint.transact({"from": self.caravan}))
        return address

    def pay(self, amount: float, memo: str) -> dict[str, Any]:
        """Caravan pays NordFreight; the memo (the payment mandate ID) is stored on the chain."""
        call = self.token.functions.pay(self.nordfreight, cents(amount), memo)
        receipt = self.w3.eth.wait_for_transaction_receipt(call.transact({"from": self.caravan}))
        event = self.token.events.Payment().process_receipt(receipt)[0]["args"]
        return {
            "tx": receipt["transactionHash"].to_0x_hex(),
            "block": receipt["blockNumber"],
            "gas": receipt["gasUsed"],
            "status": receipt["status"],
            "amount": euros(event["value"]),
            "memo": event["memo"],
        }

    def balance(self, account: str) -> str:
        return euros(self.token.functions.balanceOf(account).call())
