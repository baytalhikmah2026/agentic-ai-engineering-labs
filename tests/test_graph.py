"""Knowledge graph: entity resolution and second-degree connections, without any model."""

from sovereign_hq.memory.graph import KnowledgeGraph


def make_graph(tmp_path) -> KnowledgeGraph:
    graph = KnowledgeGraph(tmp_path / "graph.json")
    graph.add_entity("person:alice_smith", "Alice Smith", "person", ["Alice", "our CTO"])
    return graph


def test_many_names_one_person(tmp_path):
    graph = make_graph(tmp_path)
    for mention in ("Alice", "alice smith", "Our CTO", "the CTO", "Alise Smith"):
        assert graph.resolve(mention) == "person:alice_smith"
    assert graph.resolve("Bob") is None


def test_second_degree_connection_survives_saving(tmp_path):
    graph = make_graph(tmp_path)
    graph.add_fact("the CTO", "leads", "cold-chain sensor project", source="test")
    graph.add_fact("cold-chain sensor project", "partners_with", "ColdChain Air", source="test")
    graph.save()
    loaded = KnowledgeGraph(tmp_path / "graph.json")
    assert "Alice Smith leads cold-chain sensor project" in loaded.facts_about("person:alice_smith")
    assert loaded.second_degree("person:alice_smith") == [
        "Alice Smith → cold-chain sensor project → ColdChain Air"
    ]
