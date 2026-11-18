"""The retrieval quality bar, with a fake store, embedder and reranker (no servers, no models)."""

from sovereign_hq.memory.retrieval import Retriever, describe
from sovereign_hq.memory.vectors import Hit


class FakeEmbedder:
    def embed_query(self, question: str) -> list[float]:
        return [0.0]


class FakeStore:
    name = "fake"

    def __init__(self, hits: list[Hit]) -> None:
        self.hits = hits

    def query(self, vector: list[float], k: int, where: dict[str, str]) -> list[Hit]:
        return self.hits[:k]


class FakeReranker:
    def __init__(self, scores: dict[str, float]) -> None:
        self.by_text = scores

    def scores(self, question: str, texts: list[str]) -> list[float]:
        return [self.by_text[text] for text in texts]


def hit(chunk_id: str, similarity: float) -> Hit:
    meta = {"source": "doc.md", "section": chunk_id}
    return Hit(chunk_id, f"text {chunk_id}", meta, similarity)


def test_threshold_first_then_reranker_decides():
    store = FakeStore([hit("a", 0.72), hit("b", 0.61), hit("c", 0.31)])
    reranker = FakeReranker({"text a": -2.0, "text b": 5.0})
    retriever = Retriever(FakeEmbedder(), store, reranker, min_similarity=0.5, min_rerank_score=0.0)
    result = retriever.retrieve("Which carrier?")
    assert [item.hit.chunk_id for item in result.hits] == ["b"]
    assert (result.candidates, result.dropped_by_similarity, result.dropped_by_rerank) == (3, 1, 1)


def test_nothing_good_enough_says_so():
    store = FakeStore([hit("a", 0.40), hit("b", 0.35)])
    retriever = Retriever(FakeEmbedder(), store, FakeReranker({}), 0.5, 0.0)
    result = retriever.retrieve("What is the capital of Mars?")
    assert result.hits == []
    assert describe(result, "What is the capital of Mars?").startswith("No passage")
