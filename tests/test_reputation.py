"""Reputation: reviews need a real contract, chain together, and steer discovery; no-shows slash."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from sovereign_hq.federation.carrier import CarrierDesk
from sovereign_hq.federation.contract import Contract, open_contract
from sovereign_hq.federation.keys import agent_key
from sovereign_hq.federation.negotiation import Probe, load_partner, verify_bid
from sovereign_hq.federation.registry import Listing, RegistryStore, registry_app
from sovereign_hq.federation.reputation import (
    GENESIS,
    Review,
    ReviewLedger,
    check_review,
    reputation,
    review_hash,
    sign_review,
)

PARTNERS = Path(__file__).resolve().parents[1] / "agents" / "partners"


def signed_contract(tmp_path, partner_id: str) -> Contract:
    """A real PROBE, BID and countersigned contract with one of our partner carriers."""
    profile = load_partner(PARTNERS, partner_id)
    carrier_key, hq_key = agent_key(tmp_path, partner_id), agent_key(tmp_path, "hq")
    desk, lane, now = CarrierDesk(profile, carrier_key), profile.lanes[0], datetime.now(UTC)
    probe = Probe(
        probe_id=f"prb-{partner_id}",
        requester="caravan-hq",
        origin=lane.origin,
        destination=lane.destination,
        weight_kg=300,
        temperature_controlled=True,
        deadline=now + timedelta(days=30),
    )
    token = desk.handle(probe.model_dump(mode="json"), now)["token"]
    bid = verify_bid(token, carrier_key.public_key(), profile.public_url, "caravan-hq")
    contract = open_contract(bid, profile.public_url, hq_key)
    answer = desk.handle({"kind": "commit", "contract": contract.model_dump(mode="json")}, now)
    return Contract.model_validate(answer["contract"])


def review(tmp_path, contract: Contract, outcome: str, prev: str, signer: str = "hq") -> Review:
    draft = Review(
        review_id=f"rev-{outcome}",
        contract=contract,
        reviewer="caravan-hq",
        subject_url=contract.terms.provider_url,
        outcome=outcome,
        issued_at="2026-12-10T12:00:00+00:00",
        prev=prev,
    )
    return sign_review(draft, agent_key(tmp_path, signer))


def test_reviews_need_the_contracts_requester_and_chain_one_per_contract(tmp_path):
    gulf = signed_contract(tmp_path, "gulf-reefer")
    good = review(tmp_path, gulf, "delivered", GENESIS)
    assert check_review(good) == []
    ledger = ReviewLedger(tmp_path / "reviews.json")
    assert ledger.add(good) == [] and ledger.head("caravan-hq") == review_hash(good)
    again = review(tmp_path, gulf, "damaged", ledger.head("caravan-hq"))
    assert ledger.add(again) == ["this contract already has a review"]
    forged = review(tmp_path, gulf, "delivered", GENESIS, signer="gulf-reefer")  # self-praise
    assert "only the contract's requester may review its provider" in check_review(forged)
    moved = good.model_copy(update={"subject_url": "http://localhost:8399"})
    assert "the review's signature is not valid" in check_review(moved)
    assert reputation(ledger.reviews, gulf.terms.provider_url).score == 0.67  # (1+1)/(2+1)
    assert reputation([], "http://newcomer.example").score == 0.5


def test_trust_weighted_discovery_hides_a_slashed_carrier(tmp_path):
    store = RegistryStore(tmp_path / "registry-eu.json")
    for partner_id in ("gulf-reefer", "delta-cold", "anatolia-express"):
        profile = load_partner(PARTNERS, partner_id)
        store.add(
            Listing(
                url=profile.public_url,
                name=profile.name,
                organization=profile.organization,
                country=profile.country,
                skills=["freight-quote"],
                tags=[lane.tag for lane in profile.lanes],
                listed_at=datetime.now(UTC),
                registry="eu",
            )
        )
    client = TestClient(registry_app("eu", "http://eu.test", store, []))
    first = review(tmp_path, signed_contract(tmp_path, "gulf-reefer"), "delivered", GENESIS)
    assert client.post("/reviews", json=first.model_dump(mode="json")).json()["reputation"] == 0.67
    slash = review(tmp_path, signed_contract(tmp_path, "delta-cold"), "no_show", review_hash(first))
    assert client.post("/reviews", json=slash.model_dump(mode="json")).json()["reputation"] == 0.2
    trusted = client.get("/listings", params={"min_score": 0.5}).json()
    assert [(item["name"], item["reputation"]) for item in trusted] == [
        ("Gulf Reefer Lines Freight Desk", 0.67),
        ("Anatolia Express Freight Desk", 0.5),
    ]
