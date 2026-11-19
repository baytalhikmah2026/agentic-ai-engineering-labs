"""Mandate chaining: the payment points at the cart and the intent, by fingerprint.

Dana's user_authorization becomes a small JWT (typ "kb+jwt", as in SD-JWT key binding) whose
transaction_data holds the hashes of the cart mandate and the payment contents, plus the hash of
her signed intent. Change any link, and the chain no longer closes.
"""

import base64
import hashlib
import time
from datetime import datetime

from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import ECKey
from pydantic import BaseModel

from sovereign_hq.commerce.merchant import AUDIENCE, check_cart
from sovereign_hq.commerce.models import (
    INTENT_MANDATE_DATA_KEY,
    CartMandate,
    IntentMandate,
    PaymentMandate,
)
from sovereign_hq.commerce.payments import build_payment_mandate
from sovereign_hq.commerce.signing import SignatureError, mandate_hash, verify


class MandateChain(BaseModel):
    intent: str  # Dana's signed intent mandate (compact JWS)
    cart: CartMandate  # NordFreight's signed cart
    payment: PaymentMandate  # Dana's payment mandate, pointing at the other two


def token_hash(token: str) -> str:
    digest = hashlib.sha256(token.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def build_chain(intent: str, cart: CartMandate, user_key: ECKey, user: str) -> MandateChain:
    payment = build_payment_mandate(cart, user_key, user)
    claims = {
        "iss": user,
        "aud": AUDIENCE,
        "iat": int(time.time()),
        "intent_hash": token_hash(intent),
        "transaction_data": [mandate_hash(cart), mandate_hash(payment.payment_mandate_contents)],
    }
    header = {"alg": "ES256", "kid": user, "typ": "kb+jwt"}
    payment.user_authorization = jwt.encode(header, claims, user_key, algorithms=["ES256"])
    return MandateChain(intent=intent, cart=cart, payment=payment)


def verify_chain(
    chain: MandateChain, user_key: ECKey, merchant_key: ECKey, at: datetime | None = None
) -> list[str]:
    """Every link, checked as of time `at` (now by default). An empty list means intact."""
    reasons = []
    intent = None
    try:
        intent = verify(chain.intent, user_key, IntentMandate, INTENT_MANDATE_DATA_KEY)
        if intent.expired(at):
            reasons.append("intent: expired")
    except SignatureError as error:
        reasons.append(f"intent {error}")
    try:
        claims = check_cart(chain.cart, merchant_key, int(at.timestamp()) if at else None)
        if intent and intent.merchants and claims["iss"] not in intent.merchants:
            reasons.append(f"cart: {claims['iss']} is not a merchant the intent allows")
    except SignatureError as error:
        reasons.append(f"cart {error}")
    contents = chain.payment.payment_mandate_contents
    try:
        token = jwt.decode(chain.payment.user_authorization or "", user_key, algorithms=["ES256"])
        jwt.JWTClaimsRegistry(aud={"essential": True, "value": AUDIENCE}).validate(token.claims)
    except (JoseError, ValueError):
        reasons.append("payment: the user authorization is not genuine")
    else:
        data = token.claims.get("transaction_data", [])
        if token.claims.get("intent_hash") != token_hash(chain.intent):
            reasons.append("link: the payment does not point at this intent")
        if data[:1] != [mandate_hash(chain.cart)]:
            reasons.append("link: the payment does not point at this cart")
        if data[1:2] != [mandate_hash(contents)]:
            reasons.append("link: the payment contents were changed")
    details = chain.cart.contents.payment_request.details
    if (contents.payment_details_id, contents.payment_details_total) != (details.id, details.total):
        reasons.append("payment: not for this cart's order and total")
    return reasons
