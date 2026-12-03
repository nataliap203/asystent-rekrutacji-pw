"""CSV: one chunk per row, parents as blocks of whole rows with row ranges."""

from pathlib import Path

import pytest

from rag.config import Chunking
from rag.ingestion.loaders.table import load_table, read_csv
from rag.tokens import count_tokens


def write(tmp_path: Path, text: str, name: str = "progi_test.csv") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


ROWS = "kierunek,prog\n" + "".join(f"Kierunek{i},{100 + i}\n" for i in range(1, 11))


def test_read_csv_detects_delimiter_and_skips_blank_rows(tmp_path):
    path = write(tmp_path, "﻿a;b\n1;2\n\n3;4\n")
    assert read_csv(path) == (["a", "b"], [["1", "2"], ["3", "4"]])


def test_read_csv_rejects_ragged_rows(tmp_path):
    with pytest.raises(ValueError, match="columns"):
        read_csv(write(tmp_path, "a,b\n1,2,3\n"))


def test_one_chunk_per_row_as_sentence(tmp_path, tokenizer, chunking):
    _, chunks = load_table(write(tmp_path, ROWS), tokenizer, chunking)

    assert len(chunks) == 10
    assert chunks[0].page_content == "progi test. kierunek: Kierunek1. prog: 101."


def test_small_table_is_one_parent(tmp_path, tokenizer, chunking):
    parents, chunks = load_table(write(tmp_path, ROWS), tokenizer, chunking)

    assert len(parents) == 1
    assert parents[0].ref.ids == ["progi_test.csv#w1-10"]
    assert parents[0].markdown.startswith("progi test\n\nkierunek,prog\nKierunek1,101")
    assert {c.metadata["parent_id"] for c in chunks} == {parents[0].id}


def test_blocks_respect_limit_and_cover_all_rows(tmp_path, tokenizer):
    # Header block "progi test\n\nkierunek,prog" = 3 tokens, each row 1 token.
    chunking = Chunking(csv_parent_tokens=6)
    parents, chunks = load_table(write(tmp_path, ROWS), tokenizer, chunking)

    ranges = [p.ref.rows for p in parents]
    assert ranges == [(1, 3), (4, 6), (7, 9), (10, 10)]
    for parent in parents:
        assert count_tokens(parent.markdown, tokenizer) <= 6
        assert parent.markdown.startswith("progi test\n\nkierunek,prog\n")

    # Every row lands in the parent whose range contains it.
    for row, chunk in enumerate(chunks, start=1):
        parent = next(p for p in parents if p.id == chunk.metadata["parent_id"])
        first, last = parent.ref.rows
        assert first <= row <= last
        assert f"Kierunek{row}," in parent.markdown


def test_row_over_the_limit_gets_its_own_parent(tmp_path, tokenizer):
    long_value = " ".join(["x"] * 20)
    text = f"a,b\n1,2\n3,{long_value}\n5,6\n"
    parents, _ = load_table(write(tmp_path, text), tokenizer, Chunking(csv_parent_tokens=6))

    assert [p.ref.rows for p in parents] == [(1, 1), (2, 2), (3, 3)]


def test_rows_are_counted_without_blank_lines(tmp_path, tokenizer, chunking):
    parents, _ = load_table(write(tmp_path, "a,b\n1,2\n\n3,4\n"), tokenizer, chunking)
    assert parents[0].ref.rows == (1, 2)
