"""Chunking rules: small chunks, nothing lost, and the right labels on every chunk."""

from sovereign_hq.memory.chunking import chunk_document, split_text


def test_chunks_stay_small_and_lose_nothing():
    text = " ".join(f"Sentence number {n} is about cold chain rules." for n in range(60))
    chunks = split_text(text, size=300, overlap=50)
    assert len(chunks) > 1
    assert all(len(chunk) <= 300 + 50 + 1 for chunk in chunks)
    joined = " ".join(chunks)
    assert all(f"Sentence number {n} is" in joined for n in range(60))


def test_customer_notes_get_customer_and_sentiment(tmp_path):
    doc = tmp_path / "notes.md"
    doc.write_text(
        "---\ntitle: Customer notes\ntype: customer_notes\n---\n"
        "## Nordwind Pharma\nThe delivery was late and the boxes arrived damaged.\n",
        encoding="utf-8",
    )
    [chunk] = chunk_document(doc, size=600, overlap=80)
    assert chunk.chunk_id == "notes-001"
    assert chunk.text.startswith("Customer notes / Nordwind Pharma\n")
    assert chunk.metadata == {
        "source": "notes.md",
        "title": "Customer notes",
        "doc_type": "customer_notes",
        "section": "Nordwind Pharma",
        "customer": "Nordwind Pharma",
        "sentiment": "negative",
    }
