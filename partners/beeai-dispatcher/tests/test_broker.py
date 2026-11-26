"""The broker's tools and rules, checked without calling a model."""

from beeai_dispatcher.agent import build_agent, make_tools, route_legs
from beeai_dispatcher.server import broker_card


def test_the_route_becomes_legs_through_the_corridor_hubs():
    assert route_legs("Rotterdam NL", "Dubai AE") == [
        {"origin": "Rotterdam NL", "destination": "Istanbul TR"},
        {"origin": "Istanbul TR", "destination": "Dubai AE"},
    ]
    assert route_legs("Antwerp BE", "Riyadh SA") == [
        {"origin": "Antwerp BE", "destination": "Riyadh SA"}
    ]
    names = [tool.name for tool in make_tools("http://registry.test")]
    assert names == ["plan_route", "find_carriers", "customs_documents"]


def test_the_agent_has_three_rules_and_an_a2a_card():
    agent = build_agent("qwen3.5:4b", "http://localhost:11434", "http://registry.test")
    assert len(agent._requirements) == 3
    card = broker_card("http://localhost:8304")
    assert card.supported_interfaces[0].url == "http://localhost:8304/a2a"
    assert [skill.id for skill in card.skills] == ["plan-delegation"]
