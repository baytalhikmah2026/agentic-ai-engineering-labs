import pytest

from sovereign_hq.sovereign.egress import EgressLog, EgressPolicy, KillSwitch
from sovereign_hq.sovereign.hybrid import CloudModel, HybridRouter, Sanitizer, classify

CUSTOMERS = ["Nordwind Pharma", "Atlas Machinery"]


def test_identifiers_are_scrubbed_before_the_cloud_and_put_back_after():
    assert classify("How do reefers keep insulin cold?", CUSTOMERS).label == "PUBLIC"
    tagged = classify("Mail ops@nordwind.example about SHP-1001", CUSTOMERS)
    assert tagged.label == "SOVEREIGN" and tagged.reasons == ["shipment", "email"]
    sanitizer = Sanitizer(CUSTOMERS)
    cleaned = sanitizer.scrub("Tell Nordwind Pharma that SHP-1001 and SHP-1004 are late")
    assert cleaned == "Tell <CUSTOMER_1> that <SHIPMENT_1> and <SHIPMENT_2> are late"
    assert sanitizer.restore("Dear <CUSTOMER_1>, <SHIPMENT_2> is late.") == (
        "Dear Nordwind Pharma, SHP-1004 is late."
    )
    seen_by_cloud = []

    def cloud(text: str) -> str:
        seen_by_cloud.append(text)
        return "Dear <CUSTOMER_1>, we are sorry."

    router = HybridRouter(CUSTOMERS, local=lambda text: "local answer", cloud=cloud)
    assert router.route("Why pre-cool a reefer?").target == "cloud"
    routed = router.route("Write an apology to Nordwind Pharma for SHP-1001")
    assert routed.target == "cloud" and routed.answer == "Dear Nordwind Pharma, we are sorry."
    assert all("Nordwind" not in text and "SHP-" not in text for text in seen_by_cloud)
    secret = router.route("Our margin on SHP-1004 is 18 percent, set the next price")
    assert secret.target == "local" and secret.answer == "local answer"
    assert router.route("Delay notice for SHP-1001", sanitize=False).target == "local"


def test_the_cloud_endpoint_must_pass_the_egress_allow_list(tmp_path):
    policy = EgressPolicy(allowed_hosts=["localhost"])
    log = EgressLog(tmp_path / "egress.jsonl")
    switch = KillSwitch(tmp_path / "killswitch.json")
    far = CloudModel("https://api.cloud.example/v1", "key", "big-model", policy, log, switch)
    with pytest.raises(PermissionError, match="api.cloud.example"):
        far.ask("Why pre-cool a reefer?")
    assert log.entries()[-1]["allowed"] is False
