"""Dynamic routing: triage by blast radius, the security checkpoint, and the chosen path."""

from sovereign_hq.orchestration.router import Router, security_check, triage

KNOWN = {"SHP-1004", "SHP-1008", "SHP-1010"}


def test_triage_reads_the_blast_radius():
    assert triage("Where is SHP-1008?").risk == "low"
    assert triage("Quote SHP-1004 with CAR-01").risk == "medium"
    assert triage("Book CAR-04 for SHP-1010").risk == "high"
    assert security_check("Book a carrier for all shipments", KNOWN) == [
        "A high-risk task must name exactly one shipment ID.",
        "Bulk changes ('all', 'every', 'each') are not allowed for agents.",
    ]
    assert security_check("Book CAR-04 for SHP-1100", KNOWN) == ["SHP-1100 is not in the records."]


def test_each_risk_takes_its_own_path_and_the_checkpoint_blocks():
    called = []

    def worker(name):
        return lambda task: called.append(name) or f"{name} did it"

    paths = {
        "low": ("small model", worker("small")),
        "medium": ("main model", worker("main")),
        "high": ("main model + approval", worker("guarded")),
    }
    router = Router(paths, KNOWN)  # type: ignore[arg-type]
    assert router.handle("Where is SHP-1008?").path == "small model"
    assert router.handle("Compare carriers for SHP-1004").answer == "main did it"
    assert router.handle("Book CAR-04 for SHP-1010").path == "main model + approval"
    blocked = router.handle("Cancel every booking")
    assert blocked.path == "checkpoint" and blocked.answer.startswith("Refused")
    assert called == ["small", "main", "guarded"]
