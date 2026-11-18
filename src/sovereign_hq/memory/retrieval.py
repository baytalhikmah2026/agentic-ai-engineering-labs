"""Semantic retrieval with a quality bar: a threshold, a reranker and a zero-result fail-safe."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

from fastembed.rerank.cross_encoder import TextCrossEncoder
from pydantic import BaseModel, Field

from sovereign_hq.agent.tools import Tool
from sovereign_hq.memory.vectors import Hit, VectorStore

# The customers that have account notes in the company documents.
Customer = Literal[
    "Nordwind Pharma", "Atlas Machinery", "Baltic Foods", "Medina Textiles", "Helios Solar"
]


class QueryEmbedder(Protocol):
    def embed_query(self, question: str) -> list[float]: ...


class Reranker:
    """A cross-encoder that reads question and passage together and scores how well they fit."""

    def __init__(self, model_name: str, cache_dir: Path) -> None:
        self.model_name = model_name
        self.cache_dir = cache_dir
        self._model: TextCrossEncoder | None = None

    def scores(self, question: str, texts: list[str]) -> list[float]:
        if self._model is None:
            self._model = TextCrossEncoder(self.model_name, cache_dir=str(self.cache_dir))
        return [float(score) for score in self._model.rerank(question, texts)]


@dataclass(frozen=True)
class RankedHit:
    hit: Hit
    rerank_score: float


@dataclass
class RetrievalResult:
    """What passed the quality bar, best first, and how many candidates were dropped where."""

    hits: list[RankedHit] = field(default_factory=list)
    candidates: int = 0
    dropped_by_similarity: int = 0
    dropped_by_rerank: int = 0


class Retriever:
    """Two-stage retrieval: a fast, wide vector search, then a slow, sharp reranker."""

    def __init__(
        self,
        embedder: QueryEmbedder,
        store: VectorStore,
        reranker: Any,
        min_similarity: float,
        min_rerank_score: float,
        candidates: int = 10,
        top: int = 3,
    ) -> None:
        self.embedder = embedder
        self.store = store
        self.reranker = reranker
        self.min_similarity = min_similarity
        self.min_rerank_score = min_rerank_score
        self.candidates = candidates
        self.top = top

    def retrieve(self, question: str, where: dict[str, str] | None = None) -> RetrievalResult:
        found = self.store.query(self.embedder.embed_query(question), self.candidates, where or {})
        close = [hit for hit in found if hit.similarity >= self.min_similarity]
        result = RetrievalResult(
            candidates=len(found), dropped_by_similarity=len(found) - len(close)
        )
        if not close:
            return result
        scores = self.reranker.scores(question, [hit.text for hit in close])
        ranked = sorted(
            (RankedHit(hit, score) for hit, score in zip(close, scores, strict=True)),
            key=lambda item: item.rerank_score,
            reverse=True,
        )
        good = [item for item in ranked if item.rerank_score >= self.min_rerank_score]
        result.dropped_by_rerank = len(ranked) - len(good)
        result.hits = good[: self.top]
        return result


def describe(result: RetrievalResult, question: str) -> str:
    """The tool's answer: the passages that passed, or a clear 'nothing relevant' message."""
    if not result.hits:
        return (
            f"No passage in the company documents is relevant enough to answer {question!r}. "
            "Tell the user the documents do not cover this. Do not guess."
        )
    lines = []
    for n, item in enumerate(result.hits, start=1):
        meta = item.hit.metadata
        lines.append(
            f"Passage {n} ({meta['source']} / {meta['section']}, relevance "
            f"{item.rerank_score:.1f}):\n{item.hit.text}"
        )
    return "\n\n".join(lines)


class KnowledgeArgs(BaseModel):
    question: str = Field(min_length=5, description="the question, in plain words")
    customer: Customer | None = Field(
        default=None, description="only notes about this customer, or null"
    )


def build_knowledge_tools(retriever: Retriever) -> dict[str, Tool]:
    """The tool that lets an agent look things up in the company documents."""

    def search_knowledge(args: KnowledgeArgs) -> str:
        where = {"customer": args.customer} if args.customer else {}
        try:
            result = retriever.retrieve(args.question, where)
        except Exception as error:  # a down server must not end the agent's run
            return f"Error: the knowledge store is not reachable ({type(error).__name__})."
        return describe(result, args.question)

    tool = Tool(
        "search_knowledge",
        "Look up company documents: cold-chain rules, carriers, customs, customer notes.",
        KnowledgeArgs,
        search_knowledge,
    )
    return {tool.name: tool}
