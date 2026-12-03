"""PDF chunking on already rendered pages (MinerU parsing itself is not run here)."""

from pathlib import Path

from rag.config import Chunking
from rag.ingestion.loaders import pdf
from rag.models import Parent, Reference
from rag.tokens import count_tokens


def test_chunks_stay_within_their_page(monkeypatch, tokenizer):
    pages = [
        Parent(Reference("a.pdf", pages=(1,)), 1, " ".join(f"p1w{i}" for i in range(25))),
        Parent(Reference("a.pdf", pages=(2, 3)), 2, " ".join(f"p2w{i}" for i in range(7))),
    ]
    monkeypatch.setattr(pdf, "render_pages", lambda path: pages)

    parents, chunks = pdf.load_pdf(
        Path("a.pdf"), tokenizer, Chunking(chunk_tokens=10, overlap_tokens=2)
    )

    assert parents == pages
    by_parent = {p.id: [c for c in chunks if c.metadata["parent_id"] == p.id] for p in pages}
    assert len(by_parent[pages[0].id]) == 3
    assert len(by_parent[pages[1].id]) == 1
    for parent in pages:
        prefix = parent.markdown.split()[0][:3]  # "p1w" / "p2w"
        for chunk in by_parent[parent.id]:
            assert count_tokens(chunk.page_content, tokenizer) <= 10
            assert all(word.startswith(prefix) for word in chunk.page_content.split())
            assert Reference.from_dict(chunk.metadata["reference"]) == parent.ref
