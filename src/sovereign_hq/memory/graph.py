"""Knowledge graph: people, companies, shipments and carriers as nodes, facts as labelled links."""

import difflib
import json
import re
from pathlib import Path
from typing import Any

import networkx as nx
from pydantic import BaseModel, Field

from sovereign_hq.agent.tools import Tool
from sovereign_hq.core.seed import SeedData
from sovereign_hq.llm.client import LLM
from sovereign_hq.llm.structured import generate_structured

FILLER = re.compile(r"^(the|our|a|an)\s+")
EXTRACT = """Extract the facts in the text as (subject, predicate, object) triplets.
Use the names as they are written in the text. Write each predicate as a short snake_case
verb, such as works_for, leads, manages, approved, talks_to, reports_to or partners_with."""


def normalise(mention: str) -> str:
    """Compare names the forgiving way: lower case, no punctuation, no leading 'the' or 'our'."""
    text = " ".join(re.sub(r"[^\w\s-]", " ", mention.lower()).split())
    return FILLER.sub("", text)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


class KnowledgeGraph:
    """A directed graph that can hold several facts between the same two entities."""

    def __init__(self, path: Path, load: bool = True) -> None:
        self.path = path
        self.graph: Any = nx.MultiDiGraph()
        if load and path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            self.graph = nx.node_link_graph(data, directed=True, multigraph=True)
        self.aliases: dict[str, str] = {}
        for node, attrs in self.graph.nodes(data=True):
            for alias in attrs.get("aliases", []):
                self.aliases[normalise(alias)] = node

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = nx.node_link_data(self.graph)
        self.path.write_text(json.dumps(data, indent=1), encoding="utf-8")

    def add_entity(
        self, entity_id: str, name: str, kind: str, aliases: list[str] | None = None
    ) -> str:
        """Add an entity (or more names for a known one); every name points to its one ID."""
        known = set(self.graph.nodes[entity_id]["aliases"]) if entity_id in self.graph else set()
        known |= {name, *(aliases or [])}
        self.graph.add_node(entity_id, name=name, kind=kind, aliases=sorted(known))
        for alias in known:
            self.aliases[normalise(alias)] = entity_id
        return entity_id

    def resolve(self, mention: str) -> str | None:
        """Entity resolution: a known name first, then a close spelling, else unknown."""
        key = normalise(mention)
        if key in self.aliases:
            return self.aliases[key]
        close = difflib.get_close_matches(key, list(self.aliases), n=1, cutoff=0.85)
        return self.aliases[close[0]] if close else None

    def resolve_or_create(self, mention: str) -> str:
        return self.resolve(mention) or self.add_entity(f"thing:{slug(mention)}", mention, "thing")

    def link(self, subject: str, relation: str, obj: str, source: str) -> None:
        """Add a fact between two entity IDs, unless the same fact is already there."""
        existing = self.graph.get_edge_data(subject, obj, default={})
        if all(data["relation"] != relation for data in existing.values()):
            self.graph.add_edge(subject, obj, relation=relation, source=source)

    def add_fact(self, subject: str, relation: str, obj: str, source: str) -> tuple[str, str]:
        """Add a fact written with names; both names are resolved to entities first."""
        subject_id, object_id = self.resolve_or_create(subject), self.resolve_or_create(obj)
        self.link(subject_id, relation, object_id, source)
        return subject_id, object_id

    def name(self, node: str) -> str:
        return self.graph.nodes[node]["name"]

    def facts_about(self, node: str) -> list[str]:
        """Direct facts: every link going out of this entity or coming into it."""
        out = self.graph.out_edges(node, data=True)
        into = self.graph.in_edges(node, data=True)
        return [f"{self.name(node)} {d['relation']} {self.name(t)}" for _, t, d in out] + [
            f"{self.name(s)} {d['relation']} {self.name(node)}" for s, _, d in into
        ]

    def second_degree(self, node: str) -> list[str]:
        """Entities exactly two links away (in any direction), with the path between."""
        undirected = self.graph.to_undirected(as_view=True)
        paths = nx.single_source_shortest_path(undirected, node, cutoff=2)
        return [
            " → ".join(self.name(step) for step in path)
            for _, path in sorted(paths.items())
            if len(path) == 3
        ]


class Triplet(BaseModel):
    subject: str = Field(min_length=2, max_length=60)
    predicate: str = Field(pattern=r"^[a-z][a-z_]{1,30}$", description="snake_case verb")
    object: str = Field(min_length=2, max_length=60)


class Triplets(BaseModel):
    triplets: list[Triplet] = Field(max_length=12)


def extract_triplets(llm: LLM, text: str) -> list[Triplet]:
    """Let the model turn free text into (subject, predicate, object) facts."""
    messages = [{"role": "system", "content": EXTRACT}, {"role": "user", "content": text}]
    return generate_structured(llm, messages, Triplets).triplets


def build_graph(
    path: Path, seed: SeedData, entities: list[dict[str, Any]], notes: str, llm: LLM | None
) -> tuple[KnowledgeGraph, int]:
    """Build the graph from scratch: known entities, the records, then facts from free text."""
    graph = KnowledgeGraph(path, load=False)
    for entity in entities:
        graph.add_entity(entity["id"], entity["name"], entity["type"], entity["aliases"])
    for carrier_id, carrier in seed.carriers.items():
        graph.add_entity(f"carrier:{carrier_id}", carrier["name"], "carrier", [carrier_id])
    for shipment_id, shipment in seed.shipments.items():
        node = graph.add_entity(f"shipment:{shipment_id}", shipment_id, "shipment")
        customer = graph.resolve(shipment["customer"]) or graph.add_entity(
            f"company:{slug(shipment['customer'])}", shipment["customer"], "company"
        )
        graph.link(customer, "ships", node, "shipments.csv")
        if shipment["carrier_id"]:
            graph.link(node, "carried_by", f"carrier:{shipment['carrier_id']}", "shipments.csv")
    extracted = 0
    for paragraph in notes.split("\n\n") if llm is not None else []:
        for fact in extract_triplets(llm, paragraph):
            graph.add_fact(fact.subject, fact.predicate, fact.object, "team_notes.md")
            extracted += 1
    graph.save()
    return graph, extracted


class WhoArgs(BaseModel):
    name: str = Field(min_length=2, description="a person, company, carrier or shipment")


def build_graph_tools(path: Path) -> dict[str, Tool]:
    """The tool that lets an agent ask who someone is and how they are connected."""

    def who_is(args: WhoArgs) -> str:
        graph = KnowledgeGraph(path)
        node = graph.resolve(args.name)
        if node is None:
            return f"{args.name!r} is not in the knowledge graph."
        kind = graph.graph.nodes[node]["kind"]
        lines = [f"{args.name!r} is {graph.name(node)} ({kind}).", "Facts:"]
        lines += [f"- {fact}" for fact in graph.facts_about(node)]
        lines.append("Connected through one other entity:")
        lines += [f"- {path}" for path in graph.second_degree(node)[:8]]
        return "\n".join(lines)

    tool = Tool(
        "who_is",
        "Find out who or what a name refers to, its facts and its connections.",
        WhoArgs,
        who_is,
    )
    return {tool.name: tool}
