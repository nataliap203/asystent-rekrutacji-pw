"""Markdown: sections, parents by file or heading level, chunk prefixes."""

from pathlib import Path

import pytest

from rag.config import Chunking
from rag.ingestion.loaders.markdown import load_markdown, split_sections
from rag.tokens import count_tokens

DOC = """\
Wstęp bez nagłówka.

## AAA
aaaa
### BBB
bbbb
#### CCC
cccc
## DDD
dddd
"""

SECTIONS = Chunking(md_whole_file_tokens=1)  # force the section mode


def write(tmp_path: Path, text: str, name: str = "doc_file.md") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_split_sections_keeps_heading_paths():
    sections = split_sections(DOC)
    assert [s.headings for s in sections] == [
        (),
        ((2, "AAA"),),
        ((2, "AAA"), (3, "BBB")),
        ((2, "AAA"), (3, "BBB"), (4, "CCC")),
        ((2, "DDD"),),
    ]
    assert sections[1].text == "## AAA\naaaa"


def test_heading_without_content_is_skipped():
    sections = split_sections("## AAA\naaaa\n### BBB\n")
    assert [s.headings for s in sections] == [((2, "AAA"),)]


def test_heading_markup_is_stripped():
    assert split_sections("## **Bold**\ntext")[0].headings == ((2, "Bold"),)


def test_small_file_is_one_parent(tmp_path, tokenizer, chunking):
    parents, chunks = load_markdown(write(tmp_path, DOC), tokenizer, chunking)

    assert len(parents) == 1
    assert parents[0].ref.ids == ["doc_file.md"]
    assert parents[0].markdown == DOC.strip()
    assert {c.metadata["parent_id"] for c in chunks} == {parents[0].id}


def test_large_file_splits_down_to_parent_heading_level(tmp_path, tokenizer):
    parents, _ = load_markdown(write(tmp_path, DOC), tokenizer, SECTIONS)

    assert [p.ref.section for p in parents] == ["", "AAA", "AAA > BBB", "DDD"]
    # `####` does not start a parent: CCC stays inside BBB.
    bbb = parents[2]
    assert "cccc" in bbb.markdown
    assert bbb.markdown.startswith("AAA > BBB\n\n### BBB")


def test_lower_heading_level_merges_subsections(tmp_path, tokenizer):
    chunking = Chunking(md_whole_file_tokens=1, md_parent_heading_level=2)
    parents, _ = load_markdown(write(tmp_path, DOC), tokenizer, chunking)

    assert [p.ref.section for p in parents] == ["", "AAA", "DDD"]
    assert "bbbb" in parents[1].markdown and "cccc" in parents[1].markdown


def test_text_before_first_heading_uses_file_title(tmp_path, tokenizer):
    parents, chunks = load_markdown(write(tmp_path, DOC), tokenizer, SECTIONS)

    assert parents[0].ref.ids == ["doc_file.md"]
    assert parents[0].markdown.startswith("doc file\n\n")
    assert chunks[0].page_content.startswith("doc file\n\n")


def test_repeated_heading_in_different_places_gives_separate_parents(tmp_path, tokenizer):
    text = "## A\none\n## B\ntwo\n## A\nthree\n"
    parents, _ = load_markdown(write(tmp_path, text), tokenizer, SECTIONS)

    assert [p.ref.section for p in parents] == ["A", "B", "A"]
    assert len({p.id for p in parents}) == 3


def test_chunks_have_full_heading_prefix(tmp_path, tokenizer):
    _, chunks = load_markdown(write(tmp_path, DOC), tokenizer, SECTIONS)
    ccc = [c for c in chunks if "cccc" in c.page_content]

    assert len(ccc) == 1
    assert ccc[0].page_content.startswith("AAA > BBB > CCC\n\n#### CCC")


def test_chunks_do_not_cross_sections(tmp_path, tokenizer, chunking):
    _, chunks = load_markdown(write(tmp_path, DOC), tokenizer, chunking)
    for chunk in chunks:
        body = chunk.page_content.split("\n\n", 1)[1]
        assert sum(marker in body for marker in ("aaaa", "bbbb", "cccc", "dddd")) <= 1


def test_long_section_is_split_with_prefix_outside_the_limit(tmp_path, tokenizer):
    body = " ".join(f"w{i}" for i in range(30))
    path = write(tmp_path, f"## Long title here\n{body}\n")
    chunking = Chunking(chunk_tokens=10, overlap_tokens=2)
    parents, chunks = load_markdown(path, tokenizer, chunking)

    assert len(parents) == 1
    assert len(chunks) > 1
    for chunk in chunks:
        prefix, part = chunk.page_content.split("\n\n", 1)
        assert prefix == "Long title here"
        assert count_tokens(part, tokenizer) <= 10


@pytest.mark.parametrize("text", ["", "   \n", "## Only heading\n### Another\n"])
def test_file_without_content(tmp_path, tokenizer, chunking, text):
    assert load_markdown(write(tmp_path, text), tokenizer, chunking) == ([], [])
