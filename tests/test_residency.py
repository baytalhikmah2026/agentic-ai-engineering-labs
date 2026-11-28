from pathlib import Path

import pytest
from pydantic import ValidationError

from sovereign_hq.sovereign.residency import (
    RegionalKeyVault,
    ResidencyViolation,
    admit,
    border_check,
    load_residency,
)

POLICY = load_residency(Path(__file__).resolve().parents[1] / "agents" / "residency.yaml")


def envelope(origin: str, data_class: str) -> dict:
    return {"sender": "gulf-reefer", "origin_region": origin, "data_class": data_class, "body": {}}


def test_personal_data_resources_and_keys_stay_in_the_territory(tmp_path):
    POLICY.region_lock("archive-bucket", "eu-west")
    with pytest.raises(ResidencyViolation, match="outside the EU"):
        POLICY.region_lock("archive-bucket", "us-east")
    assert admit(POLICY, envelope("eu-central", "personal")).sender == "gulf-reefer"
    assert admit(POLICY, envelope("me-central", "operational")).data_class == "operational"
    with pytest.raises(ValidationError, match="personal data from me-central"):
        admit(POLICY, envelope("me-central", "personal"))
    frankfurt = RegionalKeyVault(tmp_path, "eu-central")
    sealed = frankfurt.seal("personal", "Layla Haddad, +971 50 000 0000")
    assert frankfurt.open(sealed) == "Layla Haddad, +971 50 000 0000"
    with pytest.raises(ResidencyViolation, match="only be opened in eu-central"):
        RegionalKeyVault(tmp_path, "eu-west").open(sealed)
    with pytest.raises(ResidencyViolation, match="replication"):
        frankfurt.replicate("personal", "us-east")


def test_the_speed_of_light_limits_where_a_partner_can_be():
    local = border_check(POLICY, rtt_ms=1.0, claimed_region="eu-central")
    assert local.radius_km == 100.0 and local.verdict == "inside"
    liar = border_check(POLICY, rtt_ms=1.0, claimed_region="me-central")
    assert liar.verdict == "impossible"  # Dubai is about 4,800 km from Frankfurt
    far = border_check(POLICY, rtt_ms=90.0, claimed_region="me-central")
    assert far.verdict == "unproven" and far.nearest_foreign_km == pytest.approx(637.9, abs=1)
