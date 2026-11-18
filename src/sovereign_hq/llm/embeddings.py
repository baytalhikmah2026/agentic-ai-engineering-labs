"""Embeddings: texts turned into lists of numbers that capture their meaning."""

from ollama import Client

from sovereign_hq.core.settings import Settings

# Qwen3 embedding models work best when a question says what it is looking for.
QUERY_PREFIX = "Instruct: Given a question, retrieve passages that answer it\nQuery: "


class Embedder:
    """Sends texts to the local embedding model and returns one vector per text."""

    def __init__(self, settings: Settings) -> None:
        self.model = settings.embed_model
        self._client = Client(
            host=str(settings.ollama_host).rstrip("/"), timeout=settings.request_timeout
        )

    def embed(self, texts: list[str], batch_size: int = 16) -> list[list[float]]:
        """Embed documents, a batch at a time."""
        vectors: list[list[float]] = []
        for start in range(0, len(texts), batch_size):
            response = self._client.embed(model=self.model, input=texts[start : start + batch_size])
            vectors.extend(list(vector) for vector in response.embeddings)
        return vectors

    def embed_query(self, question: str) -> list[float]:
        """Embed a question, with the instruction the model expects for searches."""
        return self.embed([QUERY_PREFIX + question])[0]
