"""The broker's brain: a BeeAI RequirementAgent with three tools and rules for using them.

A small local model may skip steps or loop. The RequirementAgent's rules keep it on track:
first plan the route (a small task graph of legs), then find carriers for the legs in Caravan's
federation of registries, then check the destination's customs papers, and only then answer.
"""

import json
import os
from itertools import pairwise

import httpx
from beeai_framework.adapters.ollama import OllamaChatModel
from beeai_framework.agents.requirement import RequirementAgent
from beeai_framework.agents.requirement.requirements.conditional import ConditionalRequirement
from beeai_framework.tools import AnyTool, tool

CORRIDORS = {  # known routes and the hubs between their legs
    ("Rotterdam NL", "Dubai AE"): ["Istanbul TR"],
    ("Antwerp BE", "Riyadh SA"): [],
}
CUSTOMS = {
    "AE": ["commercial invoice", "certificate of origin", "packing list"],
    "SA": ["commercial invoice", "certificate of origin", "SFDA import permit"],
    "TR": ["commercial invoice", "A.TR movement certificate"],
}


def route_legs(origin: str, destination: str) -> list[dict[str, str]]:
    """The legs of a trip through the corridor's hubs, as a list of {origin, destination}."""
    stops = [origin, *CORRIDORS.get((origin, destination), []), destination]
    return [{"origin": a, "destination": b} for a, b in pairwise(stops)]


def make_tools(registry_url: str) -> list[AnyTool]:
    @tool
    def plan_route(origin: str, destination: str) -> str:
        """Split a trip into legs between hubs. Use the exact place names, like 'Rotterdam NL'."""
        return json.dumps(route_legs(origin, destination))

    @tool
    def find_carriers(origin: str, destination: str, cold_chain: bool) -> str:
        """Find trusted carriers for one leg in Caravan's agent registries.
        Set cold_chain to true for goods that must stay cold (medicines, fresh food)."""
        params = {"skill": "freight-quote", "lane": f"{origin}->{destination}", "min_score": 0.4}
        listings = httpx.get(f"{registry_url}/listings", params=params, timeout=30).json()
        found = [
            {"name": item["name"], "url": item["url"], "trust": item["reputation"]}
            for item in listings
            if not cold_chain or "cold-chain" in item["tags"]
        ]
        return json.dumps(found or "no trusted carrier listed for this leg")

    @tool
    def customs_documents(country: str) -> str:
        """The documents customs asks for in a country, given as a two-letter code like 'AE'."""
        return json.dumps(CUSTOMS.get(country.upper(), ["ask a customs broker"]))

    return [plan_route, find_carriers, customs_documents]


def build_agent(model: str, ollama_url: str, registry_url: str) -> RequirementAgent:
    plan_route, find_carriers, customs_documents = make_tools(registry_url)
    return RequirementAgent(
        llm=OllamaChatModel(model, base_url=ollama_url),
        tools=[plan_route, find_carriers, customs_documents],
        requirements=[
            ConditionalRequirement(plan_route, force_at_step=1, max_invocations=1),
            ConditionalRequirement(find_carriers, only_after=[plan_route], min_invocations=1),
            ConditionalRequirement(
                customs_documents, only_after=[find_carriers], min_invocations=1
            ),
        ],
        role="Freight broker at Levant Freight Brokers in Amman, Jordan",
        instructions=[
            (
                "Turn the customer's request into a delegation plan: one line per leg with the "
                "carrier agent to send it to (name and URL), then the customs documents needed."
            ),
            "Only use carriers the tools found. Never invent prices; carriers quote them.",
        ],
    )


def agent_from_env() -> RequirementAgent:
    return build_agent(
        os.getenv("BROKER_MODEL", "qwen3.5:4b"),
        os.getenv("OLLAMA_URL", "http://localhost:11434"),
        os.getenv("REGISTRY_URL", "http://localhost:8310/eu"),
    )
