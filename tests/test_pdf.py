"""PDF chunking on already parsed pages (MinerU parsing itself is not run here)."""

from pathlib import Path

from docvortex.render._internal.common.planner import PlannedBlock
from docvortex.schema import TableBlock, TextBlock

from rag.config import Chunking
from rag.ingestion.chunking import pack_units
from rag.ingestion.loaders import pdf
from rag.models import Parent, Reference
from rag.tokens import count_tokens


def spans(text: str) -> list[dict]:
    return [{"type": "text", "content": text}]


def text_block(text: str) -> PlannedBlock:
    block = TextBlock.model_validate({"type": "text", "content": spans(text)})
    return PlannedBlock(page_idx=0, block=block, text_contents=[block.content])


def table_block(html: str) -> PlannedBlock:
    children = [
        {"type": "table_caption", "content": spans("Tabela 1. Wagi")},
        {"type": "table_body", "content": html},
        {"type": "table_footnote", "content": spans("MAT to matematyka")},
    ]
    return PlannedBlock(
        page_idx=0, block=TableBlock.model_validate({"type": "table", "content": children})
    )


def test_chunks_stay_within_their_page(monkeypatch, tokenizer):
    pages = [
        (Parent(Reference("a_b.pdf", pages=(1,)), 1, "strona 1"), ["p1 " * 6, "p1 " * 4, "p1 x"]),
        (Parent(Reference("a_b.pdf", pages=(2, 3)), 2, "strona 2"), ["p2 x"]),
    ]
    monkeypatch.setattr(pdf, "render_pages", lambda path: pages)

    parents, chunks = pdf.load_pdf(Path("a_b.pdf"), tokenizer, Chunking(pdf_chunk_tokens=10))

    assert parents == [parent for parent, _ in pages]
    assert [c.metadata["parent_id"] for c in chunks] == [parents[0].id] * 2 + [parents[1].id]
    for chunk in chunks:
        prefix, body = chunk.page_content.split("\n\n", 1)
        assert prefix == "a b"
        assert count_tokens(body, tokenizer) <= 10
    assert Reference.from_dict(chunks[-1].metadata["reference"]) == parents[1].ref


def test_page_units_are_lines_and_table_rows_while_the_parent_keeps_the_table():
    html = (
        "<table><tr><td>Kierunek</td><td>MAT</td><td>FIZ</td></tr>"
        "<tr><td>Elektronika</td><td>1,00</td><td>0,50</td></tr></table>"
    )

    page = pdf.render_page("a.pdf", 1, [text_block("Wstęp"), table_block(html)])

    assert page is not None
    parent, units = page
    assert units == [
        "Wstęp",
        "Tabela 1. Wagi",
        "Kierunek: Elektronika; MAT: 1,00; FIZ: 0,50",
        "MAT to matematyka",
    ]
    assert "| Elektronika | 1,00 | 0,50 |" in parent.markdown
    assert "Kierunek: Elektronika" not in parent.markdown


def test_unreadable_table_is_indexed_as_plain_text(caplog):
    html = "<table><tr><td>a</td><td>b</td></tr><tr><td>tylko jedna</td></tr></table>"

    page = pdf.render_page("a.pdf", 1, [table_block(html)])

    assert page is not None
    parent, units = page
    assert units == [line for line in parent.markdown.splitlines() if line.strip()]
    assert any("tylko jedna" in unit for unit in units)
    assert "indexed as plain text" in caplog.text


def test_pack_units_splits_only_units_over_the_limit(tokenizer):
    units = ["a a a", "b b", "c c c c c c c", "d"]

    assert pack_units(units, tokenizer, 5) == ["a a a\nb b", "c c c c c", "c c\nd"]
    assert pack_units([], tokenizer, 5) == []
