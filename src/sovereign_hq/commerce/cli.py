"""`sovereign-hq commerce ...`: agentic commerce with AP2 mandates (test money only)."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

import httpx
import typer
import uvicorn
from rich.console import Console
from rich.table import Table

from sovereign_hq.commerce.chain import MandateChain, build_chain, verify_chain
from sovereign_hq.commerce.directory import JWKS_PATH, CartVerifier, fetch_key_set, jwks_app
from sovereign_hq.commerce.dispute import EvidenceBundle, check, pack, summary
from sovereign_hq.commerce.hnp import HnpGuard, HnpIntentMandate
from sovereign_hq.commerce.merchant import MERCHANT, build_cart, check_cart
from sovereign_hq.commerce.models import (
    INTENT_MANDATE_DATA_KEY,
    CartMandate,
    IntentMandate,
    PaymentMandate,
)
from sovereign_hq.commerce.passkey import ApprovalError, PaymentApprover, SoftwareAuthenticator
from sovereign_hq.commerce.payments import (
    STEPS,
    MockProcessor,
    PaymentError,
    build_payment_mandate,
)
from sovereign_hq.commerce.policy import PaymentContext, PaymentPolicy, decide, history_facts
from sovereign_hq.commerce.signing import (
    SignatureError,
    mandate_hash,
    party_key,
    public_part,
    sign,
    verify,
)
from sovereign_hq.commerce.stablecoin import TestEuroChain
from sovereign_hq.core.settings import get_settings

commerce_app = typer.Typer(help="Agentic commerce with AP2 mandates (test money only).")
console = Console()
USER = "dana"  # Caravan's logistics manager, who gives the procurement agent its instructions


def folder() -> Path:
    return get_settings().commerce_dir


@commerce_app.command("intent")
def commerce_intent(
    description: Annotated[str, typer.Argument(help="What the agent may buy, in plain words")],
    merchant: Annotated[list[str] | None, typer.Option(help="Allowed merchant")] = None,
    hours: Annotated[int, typer.Option(min=1, max=720, help="Hours until it expires")] = 24,
) -> None:
    """As Dana: sign an intent mandate that tells the procurement agent what it may buy."""
    expiry = (datetime.now(UTC) + timedelta(hours=hours)).isoformat(timespec="seconds")
    mandate = IntentMandate(
        natural_language_description=description, merchants=merchant, intent_expiry=expiry
    )
    token = sign(mandate, party_key(folder(), USER), USER, INTENT_MANDATE_DATA_KEY)
    (folder() / "intent.jws").write_text(token, encoding="utf-8")
    console.print(f"Dana signed the intent mandate ({len(token)} characters).")
    console.print(f"It is valid until {expiry}.")
    console.print(f"Saved in {folder() / 'intent.jws'}")


@commerce_app.command("show-intent")
def commerce_show_intent() -> None:
    """As the agent (or anyone): check Dana's signature and show what was really authorised."""
    path = folder() / "intent.jws"
    if not path.exists():
        console.print("[red]No intent yet. Run: sovereign-hq commerce intent \"...\"[/]")
        raise typer.Exit(code=1)
    key = public_part(party_key(folder(), USER))
    try:
        token = path.read_text(encoding="utf-8").strip()
        mandate = verify(token, key, IntentMandate, INTENT_MANDATE_DATA_KEY)
    except SignatureError as error:
        console.print(f"[red]REJECTED[/]: {error}")
        raise typer.Exit(code=1) from None
    console.print("[green]Signed by Dana[/]. The agent may act on exactly this:")
    console.print_json(mandate.model_dump_json())
    if mandate.expired():
        console.print("[red]But it has expired: the agent must not use it any more.[/]")


@commerce_app.command("cart")
def commerce_cart(
    slots: Annotated[int, typer.Option(min=1, max=33, help="Refrigerated pallet slots")] = 12,
    customs: Annotated[bool, typer.Option(help="Add customs paperwork")] = True,
) -> None:
    """As NordFreight's merchant agent: build an exact cart and sign it."""
    order = {"REEFER-PALLET-RTM-MIL": slots} | ({"CUSTOMS-DOCS-EU": 1} if customs else {})
    cart = build_cart(order, party_key(folder(), MERCHANT))
    (folder() / "cart.json").write_text(cart.model_dump_json(indent=2), encoding="utf-8")
    total = cart.contents.payment_request.details.total.amount
    console.print(f"NordFreight signed cart {cart.contents.id}: {total.value:.2f} {total.currency}")
    console.print(f"The price holds until {cart.contents.cart_expiry}.")
    console.print(f"Saved in {folder() / 'cart.json'}")


@commerce_app.command("show-cart")
def commerce_show_cart() -> None:
    """As the shopping agent: check NordFreight's signature on the cart, then show it."""
    cart = CartMandate.model_validate_json((folder() / "cart.json").read_text(encoding="utf-8"))
    try:
        claims = check_cart(cart, public_part(party_key(folder(), MERCHANT)))
    except SignatureError as error:
        console.print(f"[red]REJECTED[/]: {error}")
        raise typer.Exit(code=1) from None
    details = cart.contents.payment_request.details
    table = Table(title=f"{cart.contents.merchant_name}, cart {cart.contents.id}")
    table.add_column("Item")
    table.add_column("Amount", justify="right")
    for item in details.display_items + [details.total]:
        table.add_row(item.label, f"{item.amount.value:.2f} {item.amount.currency}")
    console.print(table)
    console.print(f"[green]Signed by {claims['iss']}[/] (cart_hash {claims['cart_hash'][:12]}...).")


def processor() -> MockProcessor:
    return MockProcessor(folder() / "processor.json")


@commerce_app.command("pay")
def commerce_pay() -> None:
    """As Dana: authorise paying the current cart; the mock processor checks and authorises."""
    cart = CartMandate.model_validate_json((folder() / "cart.json").read_text(encoding="utf-8"))
    mandate = build_payment_mandate(cart, party_key(folder(), USER), USER)
    path = folder() / "payment_mandate.json"
    path.write_text(mandate.model_dump_json(indent=2), encoding="utf-8")
    contents = mandate.payment_mandate_contents
    dana = public_part(party_key(folder(), USER))
    nordfreight = public_part(party_key(folder(), MERCHANT))
    try:
        payment = processor().authorize(mandate, cart, dana, nordfreight)
    except PaymentError as error:
        console.print("[red]The processor refused:[/]")
        for reason in error.reasons:
            console.print(f"- {reason}")
        raise typer.Exit(code=1) from None
    amount = f"{payment['amount']:.2f} {payment['currency']}"
    console.print(f"Dana signed payment mandate {contents.payment_mandate_id}.")
    console.print(f"[green]Authorised[/] {amount}: reserved, not taken yet.")


@commerce_app.command("step")
def commerce_step(
    action: Annotated[str, typer.Argument(help="capture, void or refund")],
    payment_id: Annotated[str | None, typer.Argument(help="Payment mandate ID")] = None,
) -> None:
    """Move a payment on: capture or void an authorisation, refund a capture."""
    if action not in STEPS:
        console.print(f"[red]Unknown step {action!r}. Use one of: {', '.join(STEPS)}[/]")
        raise typer.Exit(code=1)
    ledger = processor()
    if not ledger.payments:
        console.print("[red]No payments yet. Run: sovereign-hq commerce pay[/]")
        raise typer.Exit(code=1)
    payment_id = payment_id or list(ledger.payments)[-1]  # the latest one
    try:
        payment = ledger.step(payment_id, action)
    except PaymentError as error:
        console.print(f"[red]{error}[/]")
        raise typer.Exit(code=1) from None
    amount = f"{payment['amount']:.2f} {payment['currency']}"
    console.print(f"{payment_id}: {payment['state']} ({amount})")


@commerce_app.command("payments")
def commerce_payments() -> None:
    """Show every payment and its history."""
    table = Table(title="Mock processor (test money)")
    for column in ("Payment", "Order", "Amount", "State", "History"):
        table.add_column(column)
    for payment_id, payment in processor().payments.items():
        history = " -> ".join(state for state, _ in payment["history"])
        amount = f"{payment['amount']:.2f} {payment['currency']}"
        table.add_row(payment_id, payment["order"], amount, payment["state"], history)
    console.print(table)


@commerce_app.command("chain")
def commerce_chain() -> None:
    """As Dana: approve paying the current cart with an authorization that points at every link."""
    intent = (folder() / "intent.jws").read_text(encoding="utf-8").strip()
    cart = CartMandate.model_validate_json((folder() / "cart.json").read_text(encoding="utf-8"))
    chain = build_chain(intent, cart, party_key(folder(), USER), USER)
    (folder() / "chain.json").write_text(chain.model_dump_json(indent=2), encoding="utf-8")
    payment_id = chain.payment.payment_mandate_contents.payment_mandate_id
    console.print(f"Built the chain for payment {payment_id}.")
    commerce_check_chain()


@commerce_app.command("check-chain")
def commerce_check_chain() -> None:
    """As anyone with the public keys: check every link of the saved mandate chain."""
    chain = MandateChain.model_validate_json((folder() / "chain.json").read_text(encoding="utf-8"))
    dana = public_part(party_key(folder(), USER))
    reasons = verify_chain(chain, dana, public_part(party_key(folder(), MERCHANT)))
    if reasons:
        console.print("[red]The chain is broken:[/]")
        for reason in reasons:
            console.print(f"- {reason}")
        raise typer.Exit(code=1)
    payment = chain.payment.payment_mandate_contents
    console.print("[green]Chain intact[/]:")
    amount = payment.payment_details_total.amount
    console.print(f"  payment {payment.payment_mandate_id} ({amount.value:.2f} {amount.currency})")
    console.print(f"  -> cart {chain.cart.contents.id}, signed by NordFreight")
    console.print("  -> intent signed by Dana")


@commerce_app.command("hnp-intent")
def commerce_hnp_intent(
    max_total: Annotated[float, typer.Option(min=1, help="EUR limit for one purchase")] = 2000,
    budget: Annotated[float, typer.Option(min=1, help="EUR for all purchases together")] = 3000,
    purchases: Annotated[int, typer.Option(min=1, max=20, help="How many purchases")] = 2,
    hours: Annotated[int, typer.Option(min=1, max=72, help="Length of the window")] = 8,
) -> None:
    """As Dana, before she leaves: sign limits the agent may buy within while she's away."""
    now = datetime.now(UTC)
    intent = HnpIntentMandate(
        natural_language_description="Refrigerated pallet slots Rotterdam to Milan, overnight",
        merchants=[MERCHANT],
        window_start=now.isoformat(timespec="seconds"),
        intent_expiry=(now + timedelta(hours=hours)).isoformat(timespec="seconds"),
        max_total=max_total,
        budget=budget,
        max_purchases=purchases,
    )
    token = sign(intent, party_key(folder(), USER), USER, INTENT_MANDATE_DATA_KEY)
    (folder() / "hnp_intent.jws").write_text(token, encoding="utf-8")
    console.print(f"Dana signed unattended limits for the next {hours} hours:")
    console.print(f"up to {purchases} purchases of at most {max_total:.2f} EUR each,")
    console.print(f"and {budget:.2f} EUR in total.")


@commerce_app.command("hnp-buy")
def commerce_hnp_buy(
    slots: Annotated[int, typer.Option(min=1, max=33, help="Refrigerated pallet slots")] = 12,
) -> None:
    """As the agent at night: get a cart from NordFreight and buy it only if Dana's limits allow."""
    token = (folder() / "hnp_intent.jws").read_text(encoding="utf-8").strip()
    cart = build_cart({"REEFER-PALLET-RTM-MIL": slots}, party_key(folder(), MERCHANT))
    total = cart.contents.payment_request.details.total.amount.value
    guard = HnpGuard(folder() / "hnp_usage.json")
    dana = public_part(party_key(folder(), USER))
    decision = guard.decide(token, cart, dana, public_part(party_key(folder(), MERCHANT)))
    if decision.approved:
        console.print(f"[green]Bought[/] {slots} slots for {total:.2f} EUR without asking Dana.")
        console.print(f"So far: {decision.purchases} purchase(s), {decision.spent:.2f} EUR spent.")
        return
    label = f"{slots} slot(s), {total:.2f} EUR"
    console.print(f"[red]Not bought[/] ({label}). The agent will ask Dana:")
    for reason in decision.reasons:
        console.print(f"- {reason}")


@commerce_app.command("jwks-serve")
def commerce_jwks_serve(
    port: Annotated[int, typer.Option(min=1024, max=65535, help="Port to publish on")] = 8220,
) -> None:
    """As NordFreight: publish the public signing key at /.well-known/jwks.json (Ctrl+C stops)."""
    app = jwks_app({MERCHANT: party_key(folder(), MERCHANT)})
    console.print(f"Publishing NordFreight's key set at http://127.0.0.1:{port}{JWKS_PATH}")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


@commerce_app.command("verify-cart")
def commerce_verify_cart(
    jwks_url: Annotated[str, typer.Option(help="The merchant's published key set")] = (
        f"http://127.0.0.1:8220{JWKS_PATH}"
    ),
) -> None:
    """As the shopping agent: verify the cart with the merchant's published keys, once."""
    cart = CartMandate.model_validate_json((folder() / "cart.json").read_text(encoding="utf-8"))
    try:
        with httpx.Client(timeout=5) as client:
            keys = fetch_key_set(client, jwks_url)
        claims = CartVerifier(keys, folder() / "seen_carts.json").verify(cart)
    except httpx.HTTPError as error:
        console.print(f"[red]Could not fetch the key set: {error}[/]")
        raise typer.Exit(code=1) from None
    except SignatureError as error:
        console.print(f"[red]REJECTED[/]: {error}")
        raise typer.Exit(code=1) from None
    console.print(f"[green]Verified[/] cart {claims['sub']} with key '{MERCHANT}' from {jwks_url}")
    console.print(f"Signature ID {claims['jti'][:12]}... is now marked as used.")


def token_chain() -> TestEuroChain:
    """Connect to Anvil and to the deployed TestEuro (its address is kept in token.json)."""
    saved = folder() / "token.json"
    address = json.loads(saved.read_text(encoding="utf-8"))["address"] if saved.exists() else None
    return TestEuroChain(get_settings().chain_url, address)


@commerce_app.command("token-deploy")
def commerce_token_deploy(
    supply: Annotated[float, typer.Option(min=1, help="tEUR to mint for Caravan")] = 10_000,
) -> None:
    """Deploy the TestEuro token on Anvil and give Caravan's agent wallet a test balance."""
    chain = token_chain()
    address = chain.deploy(supply)
    (folder() / "token.json").write_text(json.dumps({"address": address}), encoding="utf-8")
    console.print(f"TestEuro deployed at {address} on chain {chain.w3.eth.chain_id}.")
    console.print(f"Caravan's wallet {chain.caravan} holds {chain.balance(chain.caravan)} tEUR.")


@commerce_app.command("token-pay")
def commerce_token_pay() -> None:
    """Pay the latest authorised payment mandate's amount to NordFreight in tEUR."""
    mandate = PaymentMandate.model_validate_json(
        (folder() / "payment_mandate.json").read_text(encoding="utf-8")
    )
    contents = mandate.payment_mandate_contents
    chain = token_chain()
    paid = chain.pay(contents.payment_details_total.amount.value, contents.payment_mandate_id)
    console.print(f"Paid {paid['amount']} tEUR to NordFreight, memo {paid['memo']}.")
    console.print(f"Transaction {paid['tx'][:18]}... in block {paid['block']}, gas {paid['gas']}.")
    commerce_balances()


@commerce_app.command("balances")
def commerce_balances() -> None:
    """Show both wallets' tEUR balances."""
    chain = token_chain()
    console.print(f"Caravan     {chain.caravan}: {chain.balance(chain.caravan)} tEUR")
    console.print(f"NordFreight {chain.nordfreight}: {chain.balance(chain.nordfreight)} tEUR")


@commerce_app.command("dispute-pack")
def commerce_dispute_pack() -> None:
    """Pack the saved mandate chain and both public keys into one evidence file."""
    chain = MandateChain.model_validate_json((folder() / "chain.json").read_text(encoding="utf-8"))
    dana, nordfreight = party_key(folder(), USER), party_key(folder(), MERCHANT)
    bundle = pack(chain, public_part(dana), public_part(nordfreight))
    path = folder() / "dispute_bundle.json"
    path.write_text(bundle.model_dump_json(indent=2), encoding="utf-8")
    console.print(f"Evidence packed in {path}")
    console.print("Key fingerprints the arbitrator must confirm independently:")
    console.print(f"  user (Dana):            {dana.thumbprint()}")
    console.print(f"  merchant (NordFreight): {nordfreight.thumbprint()}")


@commerce_app.command("dispute-check")
def commerce_dispute_check(
    bundle_file: Annotated[Path, typer.Argument(help="The evidence file")],
    user_key: Annotated[str, typer.Option(help="Trusted fingerprint of the user's key")],
    merchant_key: Annotated[str, typer.Option(help="Trusted fingerprint of the merchant's key")],
) -> None:
    """As the arbitrator, offline: check the evidence with fingerprints you trust."""
    bundle = EvidenceBundle.model_validate_json(bundle_file.read_text(encoding="utf-8"))
    reasons = check(bundle, {"user": user_key, "merchant": merchant_key})
    if reasons:
        console.print("[red]The evidence does NOT hold:[/]")
        for reason in reasons:
            console.print(f"- {reason}")
        raise typer.Exit(code=1)
    console.print("[green]The evidence holds:[/] every signature and link, at payment time.")
    for line in summary(bundle):
        console.print(line, markup=False)


@commerce_app.command("check-payment")
def commerce_check_payment(
    present: Annotated[bool, typer.Option(help="Is Dana there to confirm?")] = True,
) -> None:
    """The policy enforcement point: decide allow, review or block for the saved chain's payment."""
    chain = MandateChain.model_validate_json((folder() / "chain.json").read_text(encoding="utf-8"))
    dana = public_part(party_key(folder(), USER))
    problems = verify_chain(chain, dana, public_part(party_key(folder(), MERCHANT)))
    contents = chain.payment.payment_mandate_contents
    now = datetime.now(UTC)
    seen, recent = history_facts(processor().payments, contents.merchant_agent, now)
    context = PaymentContext(
        merchant=contents.merchant_agent,
        amount=contents.payment_details_total.amount.value,
        currency=contents.payment_details_total.amount.currency,
        chain_problems=problems,
        human_present=present,
        merchant_seen_before=seen,
        payments_last_hour=recent,
        hour_utc=now.hour,
    )
    decision = decide(context, PaymentPolicy.load())
    colour = {"allow": "green", "review": "yellow", "block": "red"}[decision.outcome]
    amount = f"{context.amount:.2f} {context.currency}"
    console.print(f"Payment {contents.payment_mandate_id}, {amount} to {context.merchant}:")
    console.print(f"[{colour}]{decision.outcome.upper()}[/] (risk score {decision.score} of 100)")
    for reason in decision.reasons:
        console.print(f"- {reason}", markup=False)


def passkey_parts() -> tuple[SoftwareAuthenticator, PaymentApprover]:
    """Dana's phone (a software passkey) and Caravan's approval server, each with its own file."""
    phone = SoftwareAuthenticator(folder() / "passkey_phone.json")
    return phone, PaymentApprover(folder() / "passkey_server.json")


@commerce_app.command("passkey-register")
def commerce_passkey_register() -> None:
    """Once: Dana creates a passkey on her phone, and Caravan's server records its public key."""
    phone, server = passkey_parts()
    server.finish_registration(phone.register(server.start_registration()))
    console.print("Dana's passkey is registered with Caravan's payment site.")
    console.print(f"Credential {server.state['passkey']['credential_id']}, signature counter 0.")


@commerce_app.command("approve-payment")
def commerce_approve_payment(
    fingerprint: Annotated[bool, typer.Option(help="Does Dana's fingerprint match?")] = True,
) -> None:
    """Ask Dana to approve the saved chain's payment with her passkey and fingerprint."""
    chain = MandateChain.model_validate_json((folder() / "chain.json").read_text(encoding="utf-8"))
    contents = chain.payment.payment_mandate_contents
    amount = contents.payment_details_total.amount
    phone, server = passkey_parts()
    try:
        challenge = server.start_approval(mandate_hash(contents))
        console.print(f"Dana's phone asks: approve {amount.value:.2f} {amount.currency} to "
                      f"{contents.merchant_agent} ({contents.payment_mandate_id})?")
        answer = phone.approve(challenge, fingerprint_ok=fingerprint)
        counter = server.finish_approval(mandate_hash(contents), answer)
    except ApprovalError as error:
        console.print(f"[red]Not approved[/]: {error}")
        raise typer.Exit(code=1) from None
    console.print(f"[green]Approved[/] by Dana's fingerprint (signature counter {counter}).")
