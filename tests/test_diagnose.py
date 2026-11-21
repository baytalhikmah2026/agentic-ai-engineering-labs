"""Automated diagnosis: evidence from the trace first, then the root cause and a post-mortem."""

from helpers import FakeLLM

from sovereign_hq.healing.diagnose import (
    diagnose,
    environment_snapshot,
    failed_span,
    find_suspects,
    latency_table,
    postmortem_markdown,
    sample_incident,
)

STATE = {"cpus": 8, "load_1min": None, "memory_free_gb": None, "disk_free_gb": 120.0}


def test_the_slow_earlier_step_is_the_suspect_not_the_parent(monkeypatch):
    spans = sample_incident()
    failed = failed_span(spans)
    assert failed["name"] == "tool.quote_shipment"  # the innermost failure, not agent.dana
    suspects = find_suspects(spans, failed)
    assert [(s.name, s.why) for s in suspects] == [("tool.fx_rates", "151x slower than usual")]
    assert latency_table(spans)["tool.fx_rates"]["count"] == 3
    monkeypatch.setenv("SHQ_MCP_TOKEN", "very-secret")
    environment = environment_snapshot()
    assert "SHQ_MCP_TOKEN" in environment["shq_settings_set"]
    assert "very-secret" not in str(environment)


def test_the_model_connects_the_evidence_and_the_post_mortem_is_written():
    cause = {
        "title": "Slow currency service broke the quote",
        "root_cause_span": "tool.fx_rates",
        "explanation": "fx_rates timed out and returned {}, so quote_shipment found no USD.",
        "confidence": 0.8,
        "fixes": ["Treat an empty rate table as an error", "Add a circuit breaker to fx_rates"],
    }
    result = diagnose(FakeLLM([cause]), sample_incident())
    assert result.decided_by == "model" and result.verified
    markdown = postmortem_markdown(result, environment_snapshot(), STATE)
    assert markdown.startswith("# Post-mortem: Slow currency service broke the quote")
    assert "| `tool.fx_rates` | 2510 | 6200 | 151x slower than usual |" in markdown
    invented = diagnose(FakeLLM([cause | {"root_cause_span": "database"}]), sample_incident())
    assert not invented.verified  # the model named a step that isn't in the evidence
