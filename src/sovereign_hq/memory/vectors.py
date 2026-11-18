"""Vector stores: Chroma (our main store) and Pinecone Local, behind one small interface."""

from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlparse

import chromadb
from pinecone import Pinecone, ServerlessSpec

from sovereign_hq.core.settings import Settings
from sovereign_hq.llm.embeddings import Embedder
from sovereign_hq.memory.chunking import Chunk

COLLECTION = "knowledge"


@dataclass(frozen=True)
class Hit:
    """One retrieved chunk with its cosine similarity to the question (1.0 = same meaning)."""

    chunk_id: str
    text: str
    metadata: dict[str, Any]
    similarity: float


class VectorStore(Protocol):
    name: str

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]]) -> None: ...

    def query(self, vector: list[float], k: int, where: dict[str, str]) -> list[Hit]: ...


class ChromaStore:
    """A collection in the Chroma server, measured with cosine distance."""

    name = "chroma"

    def __init__(self, url: str) -> None:
        self.url = urlparse(url)
        self._collection: Any = None

    def collection(self) -> Any:
        if self._collection is None:
            client = chromadb.HttpClient(host=self.url.hostname or "localhost", port=self.url.port)
            self._collection = client.get_or_create_collection(
                COLLECTION,
                configuration={"hnsw": {"space": "cosine"}},
                embedding_function=None,
            )
        return self._collection

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        self.collection().upsert(
            ids=[chunk.chunk_id for chunk in chunks],
            embeddings=vectors,
            documents=[chunk.text for chunk in chunks],
            metadatas=[chunk.metadata for chunk in chunks],
        )

    def query(self, vector: list[float], k: int, where: dict[str, str]) -> list[Hit]:
        conditions = [{key: value} for key, value in where.items()]
        filters = {"$and": conditions} if len(conditions) > 1 else (conditions or [None])[0]
        result = self.collection().query(
            query_embeddings=[vector],
            n_results=k,
            where=filters,
            include=["documents", "metadatas", "distances"],
        )
        return [
            Hit(chunk_id, text, dict(meta), 1.0 - distance)
            for chunk_id, text, meta, distance in zip(
                result["ids"][0],
                result["documents"][0],
                result["metadatas"][0],
                result["distances"][0],
                strict=True,
            )
        ]


class PineconeStore:
    """An index in Pinecone Local (the same code works with Pinecone's cloud and a real key)."""

    name = "pinecone"

    def __init__(self, url: str, api_key: str = "pclocal") -> None:
        self.url = url
        self.client = Pinecone(api_key=api_key, host=url)
        self._index: Any = None

    def index(self, dimension: int | None = None) -> Any:
        if self._index is None:
            if not self.client.indexes.exists(COLLECTION):
                if dimension is None:
                    return None
                self.client.indexes.create(
                    name=COLLECTION,
                    dimension=dimension,
                    metric="cosine",
                    spec=ServerlessSpec(cloud="aws", region="us-east-1"),
                )
            host = self.client.indexes.describe(COLLECTION).host
            if self.url.startswith("http://"):
                # Pinecone Local speaks plain HTTP; keep the scheme we connected with.
                host = "http://" + host.split("://", 1)[-1]
            self._index = self.client.index(host=host)
        return self._index

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        records = [
            {
                "id": chunk.chunk_id,
                "values": vector,
                "metadata": {**chunk.metadata, "text": chunk.text},
            }
            for chunk, vector in zip(chunks, vectors, strict=True)
        ]
        self.index(dimension=len(vectors[0])).upsert(vectors=records, show_progress=False)

    def query(self, vector: list[float], k: int, where: dict[str, str]) -> list[Hit]:
        index = self.index()
        if index is None:
            return []
        result = index.query(
            vector=vector,
            top_k=k,
            filter={key: {"$eq": value} for key, value in where.items()} or None,
            include_metadata=True,
        )
        hits = []
        for match in result.matches:
            meta = dict(match.metadata or {})
            hits.append(Hit(match.id, meta.pop("text", ""), meta, float(match.score)))
        return hits


def ingest(chunks: list[Chunk], embedder: Embedder, store: VectorStore) -> int:
    """Embed every chunk and store it with its text and labels; returns how many."""
    if not chunks:
        return 0
    store.upsert(chunks, embedder.embed([chunk.text for chunk in chunks]))
    return len(chunks)


def make_store(settings: Settings, name: str | None = None) -> VectorStore:
    """The vector store chosen by name, or by the SHQ_VECTOR_STORE setting."""
    if (name or settings.vector_store) == "pinecone":
        return PineconeStore(settings.pinecone_url)
    return ChromaStore(settings.chroma_url)
