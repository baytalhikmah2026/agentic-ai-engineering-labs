"""Contracts: one canonical text, one fingerprint, two signatures, and no changed terms."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from sovereign_hq.federation.carrier import CarrierDesk
from sovereign_hq.federation.contract import (
    Contract,
    canonical_json,
    fingerprint,
    open_contract,
    verify_contract,
)
from sovereign_hq.federation.keys import agent_key
from sovereign_hq.federation.negotiation import Probe, load_partner, verify_bid

PARTNERS = Path(__file__).resolve().parents[1] / "agents" / "partners"


def test_the_same_terms_always_give_the_same_text_and_fingerprint():
    assert canonical_json({"b": 1, "a": "Dubaï"}) == canonical_json({"a": "Dubaï", "b": 1})
    assert canonical_json({"b": 1, "a": "x"}) == b'{"a":"x","b":1}'
    with pytest.raises(TypeError, match="cents"):
        canonical_json({"price": 609.13})


def test_a_contract_is_countersigned_once_and_only_for_the_offered_terms(tmp_path):
    gulf = load_partner(PARTNERS, "gulf-reefer")
    carrier_key, hq_key = agent_key(tmp_path, gulf.partner_id), agent_key(tmp_path, "hq")
    desk = CarrierDesk(gulf, carrier_key)
    now = datetime.now(UTC)
    probe = Probe(
        probe_id="prb-1",
        requester="caravan-hq",
        origin="Antwerp BE",
        destination="Riyadh SA",
        weight_kg=310,
        temperature_controlled=True,
        deadline=now + timedelta(days=21),
    )
    token = desk.handle(probe.model_dump(mode="json"), now)["token"]
    bid = verify_bid(token, carrier_key.public_key(), gulf.public_url, "caravan-hq")

    cheaper = open_contract(bid.model_copy(update={"price_eur": 509.13}), gulf.public_url, hq_key)
    refused = desk.handle({"kind": "commit", "contract": cheaper.model_dump(mode="json")}, now)
    assert refused == {"kind": "refused", "reason": "the terms differ from our BID"}

    contract = open_contract(bid, gulf.public_url, hq_key)
    assert contract.terms.price_cents == 60913
    answer = desk.handle({"kind": "commit", "contract": contract.model_dump(mode="json")}, now)
    signed = Contract.model_validate(answer["contract"])
    assert answer["kind"] == "countersigned" and verify_contract(signed) == []
    assert fingerprint(signed.terms) == contract.fingerprint

    again = desk.handle({"kind": "commit", "contract": contract.model_dump(mode="json")}, now)
    assert again["reason"] == "this offer is no longer open"  # booked once, never twice
    forged = signed.model_copy(update={"terms": signed.terms.model_copy(update={"price_cents": 1})})
    assert "the terms don't match the fingerprint" in verify_contract(forged)
