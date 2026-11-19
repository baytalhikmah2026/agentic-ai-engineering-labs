"""Golden scenarios and the CI gate: facts from the records, plain-code scoring, a 2-point limit."""

from sovereign_hq.core.seed import SeedData
from sovereign_hq.ops.golden import Recording, build_scenarios, evaluate, score


def test_the_golden_scenarios_come_from_the_records_and_are_scored_by_facts(settings):
    scenarios = build_scenarios(SeedData(settings.data_dir))
    assert len(scenarios) == 52 and len({scenario.id for scenario in scenarios}) == 52
    customs = scenarios[3]  # SHP-1001 goes to Dubai AE
    assert customs.profile == "customs_clerk"
    assert customs.expect == ["commercial invoice", "certificate of origin", "packing list"]
    status = scenarios[0]
    assert score(status, "SHP-1001 is In Transit, expected on 2026-11-20.").score == 1.0
    unknown = scenarios[48]
    assert unknown.question == "Where is shipment SHP-9999?"
    bad = score(unknown, "SHP-9999 is with CAR-03.")
    assert bad.score == 0.5 and bad.forbidden == ["CAR-"]


def test_the_gate_allows_a_small_dip_and_breaks_on_a_regression(settings):
    scenarios = build_scenarios(SeedData(settings.data_dir))
    perfect = [Recording(id=s.id, status="answered", answer=" ".join(s.expect)) for s in scenarios]
    report = evaluate(scenarios, perfect, baseline=100.0)
    assert report.accuracy == 100.0 and report.passed
    one_worse = [Recording(id="g001", status="answered", answer="No idea.")] + perfect[1:]
    assert evaluate(scenarios, one_worse, baseline=100.0).accuracy == 98.1  # 1 of 52: allowed
    assert evaluate(scenarios, one_worse, baseline=100.0).passed
    two_missing = perfect[2:]
    report = evaluate(scenarios, two_missing, baseline=100.0)
    assert report.accuracy == 96.2 and not report.passed
    assert report.unanswered == ["g001", "g002"]
