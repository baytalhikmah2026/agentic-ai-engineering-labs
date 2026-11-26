"""Reputation: signed reviews backed by real contracts, chained, and turned into a trust score.

Anyone can write "this carrier is great". A review only counts here if it comes with the signed
contract it is about, is signed by that contract's requester, and names the contract's provider.
So no one can review a partner they never did business with, or review themselves, and each
contract earns one review. Every reviewer chains its reviews (each names the hash of the one
before), so a reviewer can't quietly rewrite its own history.

The score is a beta reputation: start at 1 good and 1 bad "imaginary" experience (0.5 for a
newcomer), then add real ones. A broken commitment (no show) weighs three times: that's slashing.
"""

import hashlib
import json
from pathlib import Path
from typing import Literal

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import BaseModel

from sovereign_hq.federation.contract import (
    Contract,
    Signature,
    canonical_json,
    sign_fingerprint,
    signature_valid,
    verify_contract,
)

Outcome = Literal["delivered", "late", "damaged", "no_show"]
WEIGHTS: dict[str, tuple[float, float]] = {  # (good, bad) experiences per review
    "delivered": (1.0, 0.0),
    "late": (0.5, 0.5),
    "damaged": (0.0, 1.0),
    "no_show": (0.0, 3.0),  # slashing: a broken commitment counts three times
}
GENESIS = "0" * 64  # the "previous hash" of a reviewer's first review


class Review(BaseModel):
    review_id: str
    contract: Contract
    reviewer: str
    subject_url: str
    outcome: Outcome
    hours_late: int = 0
    note: str = ""
    issued_at: str
    prev: str = GENESIS
    signature: Signature | None = None


class Reputation(BaseModel):
    score: float
    reviews: int
    good: float
    bad: float


def review_hash(review: Review) -> str:
    """SHA-256 of the canonical review without its signature: what the reviewer signs."""
    body = review.model_dump(exclude={"signature"})
    return hashlib.sha256(canonical_json(body)).hexdigest()


def sign_review(review: Review, key: Ed25519PrivateKey) -> Review:
    signature = sign_fingerprint(review_hash(review), key, review.reviewer)
    return review.model_copy(update={"signature": signature})


def check_review(review: Review) -> list[str]:
    """Everything that stops a review from counting; empty means it counts."""
    contract = review.contract
    problems = [f"contract: {problem}" for problem in verify_contract(contract)]
    if review.signature is None:
        return [*problems, "the review is not signed"]
    if review.signature.kid != contract.requester_signature.kid:
        problems.append("only the contract's requester may review its provider")
    elif not signature_valid(review_hash(review), review.signature, contract.requester_jwk):
        problems.append("the review's signature is not valid")
    if review.subject_url.rstrip("/") != contract.terms.provider_url:
        problems.append("the review is not about the contract's provider")
    return problems


def reputation(reviews: list[Review], subject_url: str) -> Reputation:
    """Beta reputation from the reviews about one agent; 0.5 with no reviews."""
    about = [item for item in reviews if item.subject_url.rstrip("/") == subject_url.rstrip("/")]
    good = sum(WEIGHTS[item.outcome][0] for item in about)
    bad = sum(WEIGHTS[item.outcome][1] for item in about)
    score = round((1 + good) / (2 + good + bad), 2)
    return Reputation(score=score, reviews=len(about), good=good, bad=bad)


class ReviewLedger:
    """An append-only, hash-chained list of reviews in a JSON file."""

    def __init__(self, path: Path) -> None:
        self.path = path
        raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        self.reviews = [Review.model_validate(item) for item in raw]

    def head(self, reviewer: str) -> str:
        """The hash of this reviewer's latest review, which its next review must name."""
        own = [item for item in self.reviews if item.reviewer == reviewer]
        return review_hash(own[-1]) if own else GENESIS

    def add(self, review: Review) -> list[str]:
        """Append a review if it counts, chains on correctly and its contract is new here."""
        problems = check_review(review)
        if review.prev != self.head(review.reviewer):
            problems.append("the review doesn't chain onto the reviewer's last review")
        fingerprint = review.contract.fingerprint
        if any(item.contract.fingerprint == fingerprint for item in self.reviews):
            problems.append("this contract already has a review")
        if not problems:
            self.reviews.append(review)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            data = [item.model_dump(mode="json") for item in self.reviews]
            self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return problems

    def broken_links(self) -> list[str]:
        """Review IDs whose chain link doesn't match what came before."""
        heads: dict[str, str] = {}
        broken = []
        for item in self.reviews:
            if item.prev != heads.get(item.reviewer, GENESIS):
                broken.append(item.review_id)
            heads[item.reviewer] = review_hash(item)
        return broken
