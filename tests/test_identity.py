from datetime import date

import pytest

from sovereign_hq.sovereign.identity import (
    IdentityError,
    MandateGate,
    SecureElement,
    b64decode,
    issue_credential,
    new_request,
    present,
    split,
    verify_presentation,
    wallet_key,
)

SELECTIVE = {
    "given_name": "Layla",
    "family_name": "Haddad",
    "birthdate": "1988-04-12",
    "role": "Operations Manager",
    "mandate": {"actions": ["book_carrier"], "max_eur": 2500, "valid_until": "2027-06-30"},
}


def make_credential(tmp_path):
    issuer = wallet_key(tmp_path / "issuer.jwk.json")
    element = SecureElement(tmp_path / "se.jwk.json")
    visible = {"sub": "agent:caravan-hq"}
    holder = element.public_jwk()
    credential = issue_credential(issuer, "https://wallet.test", holder, visible, SELECTIVE)
    return issuer, element, credential


def test_the_agent_shows_only_what_is_asked_and_stays_within_its_mandate(tmp_path):
    issuer, element, credential = make_credential(tmp_path)
    payload = b64decode(split(credential)[0].split(".")[1])
    assert b"Haddad" not in payload and b"_sd" in payload  # the signed part holds only hashes
    request = new_request("gulf-reefer", ["role", "mandate"], "who do you act for?")
    seen = verify_presentation(present(credential, request, element), issuer, request)
    assert seen["sub"] == "agent:caravan-hq" and seen["role"] == "Operations Manager"
    assert "family_name" not in seen and "birthdate" not in seen
    gate = MandateGate(seen["mandate"])
    assert gate.check("book_carrier", 1800, date(2026, 12, 1)) == ""
    assert "above the mandate's limit" in gate.check("book_carrier", 3000, date(2026, 12, 1))
    assert "not in the mandate" in gate.check("sign_contract", 10, date(2026, 12, 1))
    assert "ended" in gate.check("book_carrier", 10, date(2027, 7, 1))


def test_replays_added_claims_and_stolen_credentials_are_refused(tmp_path):
    issuer, element, credential = make_credential(tmp_path)
    request = new_request("gulf-reefer", ["role"], "who do you act for?")
    presentation = present(credential, request, element)
    later = new_request("gulf-reefer", ["role"], "who do you act for?")
    with pytest.raises(IdentityError, match="replay"):
        verify_presentation(presentation, issuer, later)
    issuer_jwt, disclosures, kb_jwt = split(presentation)
    birthdate = [d for d in split(credential)[1] if d not in disclosures][2]
    padded = "~".join([issuer_jwt, *disclosures, birthdate, kb_jwt])
    with pytest.raises(IdentityError, match="changed after the holder signed"):
        verify_presentation(padded, issuer, request)
    thief = SecureElement(tmp_path / "thief.jwk.json")
    with pytest.raises(IdentityError, match="not signed by the credential's holder"):
        verify_presentation(present(credential, request, thief), issuer, request)
