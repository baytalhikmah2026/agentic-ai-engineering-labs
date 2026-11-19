"""Dispute evidence: the mandate chain and its public keys in one file, checked offline.

The arbitrator trusts key fingerprints (RFC 7638 thumbprints) obtained independently, for example
from Dana's company registry entry and NordFreight's published key set, never the keys in the file.
"""

from datetime import UTC, datetime
from typing import Any

from joserfc.jwk import ECKey
from pydantic import BaseModel, Field

from sovereign_hq.commerce.chain import MandateChain, verify_chain
from sovereign_hq.commerce.models import INTENT_MANDATE_DATA_KEY, IntentMandate
from sovereign_hq.commerce.signing import verify


class EvidenceBundle(BaseModel):
    chain: MandateChain
    keys: dict[str, dict[str, Any]]  # public JWKs: "user" and "merchant"
    onchain: dict[str, Any] | None = None  # the stablecoin payment, if there was one
    packed_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds"))


def pack(
    chain: MandateChain, user: ECKey, merchant: ECKey, onchain: dict[str, Any] | None = None
) -> EvidenceBundle:
    keys = {"user": user.as_dict(private=False), "merchant": merchant.as_dict(private=False)}
    return EvidenceBundle(chain=chain, keys=keys, onchain=onchain)


def check(bundle: EvidenceBundle, trusted: dict[str, str]) -> list[str]:
    """Everything an arbitrator checks, as of the moment of payment. Empty list: it holds."""
    reasons = []
    keys = {role: ECKey.import_key(jwk) for role, jwk in bundle.keys.items()}
    for role, key in keys.items():
        if key.thumbprint() != trusted.get(role):
            reasons.append(f"keys: the {role} key in the bundle is not the trusted one")
    if reasons:
        return reasons  # with unknown keys, every signature check would prove nothing
    contents = bundle.chain.payment.payment_mandate_contents
    paid_at = datetime.fromisoformat(contents.timestamp)
    reasons += verify_chain(bundle.chain, keys["user"], keys["merchant"], at=paid_at)
    if bundle.onchain and bundle.onchain.get("memo") != contents.payment_mandate_id:
        reasons.append("onchain: the chain payment's memo names another payment mandate")
    return reasons


def summary(bundle: EvidenceBundle) -> list[str]:
    """The story in plain words, read from the signed parts only."""
    user_key = ECKey.import_key(bundle.keys["user"])
    intent = verify(bundle.chain.intent, user_key, IntentMandate, INTENT_MANDATE_DATA_KEY)
    cart = bundle.chain.cart.contents
    payment = bundle.chain.payment.payment_mandate_contents
    lines = [
        f"Instruction (signed by the user): {intent.natural_language_description}",
        f"Allowed merchants: {', '.join(intent.merchants or ['any'])}",
        f"Valid until: {intent.intent_expiry}",
        f"Offer (signed by {cart.merchant_name}), cart {cart.id}:",
    ]
    for item in cart.payment_request.details.display_items:
        lines.append(f"  {item.label}: {item.amount.value:.2f} {item.amount.currency}")
    total = payment.payment_details_total.amount
    lines.append(f"Payment {payment.payment_mandate_id}: {total.value:.2f} {total.currency}")
    lines.append(f"  approved by the user at {payment.timestamp}")
    if bundle.onchain:
        onchain = bundle.onchain
        lines.append(f"On chain: transaction {onchain['tx'][:18]}..., block {onchain['block']}")
    return lines
