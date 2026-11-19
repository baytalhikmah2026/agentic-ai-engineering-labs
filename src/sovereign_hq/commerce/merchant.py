"""NordFreight's merchant agent: it builds an exact cart and signs it (the AP2 cart mandate)."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import ECKey, KeySet

from sovereign_hq.commerce.models import (
    CartContents,
    CartMandate,
    PaymentCurrencyAmount,
    PaymentDetailsInit,
    PaymentItem,
    PaymentMethodData,
    PaymentRequest,
)
from sovereign_hq.commerce.signing import SignatureError, mandate_hash

MERCHANT = "nordfreight"
AUDIENCE = "caravan-payments"  # who the merchant's signature is meant for: Caravan's payment side
CART_MINUTES = 15  # a signed price holds for 15 minutes
CATALOGUE = {
    "REEFER-PALLET-RTM-MIL": ("Refrigerated pallet slot, Rotterdam to Milan", 145.00),
    "CUSTOMS-DOCS-EU": ("Customs paperwork for one shipment", 35.00),
}


def euros(value: float) -> PaymentCurrencyAmount:
    return PaymentCurrencyAmount(currency="EUR", value=round(value, 2))


def build_cart(order: dict[str, int], key: ECKey, now: datetime | None = None) -> CartMandate:
    """Price the order from the catalogue, then sign the cart_hash of the exact contents."""
    now = now or datetime.now(UTC)
    items = []
    for sku, quantity in order.items():
        label, price = CATALOGUE[sku]
        line = f"{quantity} x {label} ({sku})"
        items.append(PaymentItem(label=line, amount=euros(price * quantity)))
    total = sum(item.amount.value for item in items)
    cart_id = f"cart-{uuid.uuid4().hex[:8]}"
    contents = CartContents(
        id=cart_id,
        user_cart_confirmation_required=True,
        payment_request=PaymentRequest(
            method_data=[PaymentMethodData(supported_methods="https://caravan.example/pay")],
            details=PaymentDetailsInit(
                id=f"order-{cart_id[5:]}",
                display_items=items,
                total=PaymentItem(label="Total", amount=euros(total)),
            ),
        ),
        cart_expiry=(now + timedelta(minutes=CART_MINUTES)).isoformat(timespec="seconds"),
        merchant_name="NordFreight Reefer Lines",
    )
    issued = int(now.timestamp())
    claims = {
        "iss": MERCHANT,
        "sub": contents.id,
        "aud": AUDIENCE,
        "iat": issued,
        "exp": issued + CART_MINUTES * 60,
        "jti": uuid.uuid4().hex,  # a unique ID for this signature
        "cart_hash": mandate_hash(contents),
    }
    token = jwt.encode({"alg": "ES256", "kid": MERCHANT}, claims, key, algorithms=["ES256"])
    return CartMandate(contents=contents, merchant_authorization=token)


def check_cart(
    cart: CartMandate, merchant_key: ECKey | KeySet, now: int | None = None
) -> dict[str, Any]:
    """Merchant's signature, meant for us, still fresh, and covering these exact contents."""
    if not cart.merchant_authorization:
        raise SignatureError("merchant: the cart is not signed")
    claims_rules = jwt.JWTClaimsRegistry(
        now=now,
        iss={"essential": True, "value": MERCHANT},
        aud={"essential": True, "value": AUDIENCE},
        exp={"essential": True},
        jti={"essential": True},
    )
    try:
        token = jwt.decode(cart.merchant_authorization, merchant_key, algorithms=["ES256"])
        claims_rules.validate(token.claims)
    except (JoseError, ValueError) as error:
        raise SignatureError(f"merchant: {error}") from None
    if token.claims.get("sub") != cart.contents.id:
        raise SignatureError("merchant: the signature belongs to another cart")
    if token.claims.get("cart_hash") != mandate_hash(cart.contents):
        raise SignatureError("cart_hash: the contents are not what the merchant signed")
    return token.claims
