"""Context-aware chunking: split documents by section, then into small overlapping pieces."""

import re
from dataclasses import dataclass, field
from pathlib import Path

# Try the biggest natural break first: paragraph, line, sentence, word.
SEPARATORS = ["\n\n", "\n", ". ", " "]
POSITIVE = {"happy", "pleased", "praised", "thanks", "great", "reliable"}
NEGATIVE = {"complaint", "damaged", "delay", "late", "missing", "failed", "fails", "hold"}


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    text: str
    metadata: dict[str, str] = field(default_factory=dict)


def _split(text: str, size: int, separators: list[str]) -> list[str]:
    """Cut at the biggest separator found; cut parts that are still too big with smaller ones."""
    if len(text) <= size:
        return [text]
    for i, separator in enumerate(separators):
        if separator in text:
            parts = text.split(separator)
            parts = [part + separator for part in parts[:-1]] + [parts[-1]]
            pieces: list[str] = []
            for part in parts:
                if len(part) > size:
                    pieces.extend(_split(part, size, separators[i + 1 :]))
                else:
                    pieces.append(part)
            return [piece for piece in pieces if piece.strip()]
    return [text[start : start + size] for start in range(0, len(text), size)]


def split_text(text: str, size: int, overlap: int) -> list[str]:
    """Chunks of at most size characters, each starting with a little of the one before."""
    merged: list[str] = []
    for piece in _split(text.strip(), size, SEPARATORS):
        if merged and len(merged[-1]) + len(piece) <= size:
            merged[-1] += piece
        else:
            merged.append(piece)
    chunks = []
    for n, chunk in enumerate(merged):
        if n and overlap:
            tail = merged[n - 1][-overlap:]
            tail = tail[tail.find(" ") + 1 :] if " " in tail else tail
            chunk = f"{tail.strip()} {chunk.strip()}"
        chunks.append(chunk.strip())
    return chunks


def read_front_matter(text: str) -> tuple[dict[str, str], str]:
    """Split a '--- key: value ---' header from the document body."""
    match = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    if match is None:
        return {}, text
    lines = [line.split(": ", 1) for line in match.group(1).splitlines() if ": " in line]
    return {key.strip(): value.strip() for key, value in lines}, text[match.end() :]


def sentiment(text: str) -> str:
    """A simple word-list sentiment: positive, negative or neutral."""
    words = set(re.findall(r"[a-z]+", text.lower()))
    score = len(words & POSITIVE) - len(words & NEGATIVE)
    return "positive" if score > 0 else "negative" if score < 0 else "neutral"


def chunk_document(path: Path, size: int, overlap: int) -> list[Chunk]:
    """Cut one Markdown document into chunks, each tagged with where it came from."""
    meta, body = read_front_matter(path.read_text(encoding="utf-8"))
    title = meta.get("title", path.stem)
    doc_type = meta.get("type", "document")
    chunks: list[Chunk] = []
    for section in re.split(r"(?m)^## ", body):
        if not section.strip():
            continue
        heading, _, content = section.partition("\n")
        heading = heading.strip()
        for piece in split_text(content, size, overlap):
            chunks.append(
                Chunk(
                    chunk_id=f"{path.stem}-{len(chunks) + 1:03d}",
                    text=f"{title} / {heading}\n{piece}",
                    metadata={
                        "source": path.name,
                        "title": title,
                        "doc_type": doc_type,
                        "section": heading,
                        "customer": heading if doc_type == "customer_notes" else "",
                        "sentiment": sentiment(piece),
                    },
                )
            )
    return chunks


def load_chunks(docs_dir: Path, size: int, overlap: int) -> list[Chunk]:
    """Chunks of every Markdown document in the folder, in file-name order."""
    return [
        chunk
        for path in sorted(docs_dir.glob("*.md"))
        for chunk in chunk_document(path, size, overlap)
    ]
