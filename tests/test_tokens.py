"""Token counting and the sliding-window splitter."""

from itertools import pairwise

import pytest

from rag.tokens import count_tokens, split_tokens


def words(n: int, start: int = 0) -> str:
    return " ".join(f"w{i}" for i in range(start, start + n))


def test_count_tokens(tokenizer):
    assert count_tokens(words(7), tokenizer) == 7
    assert count_tokens("", tokenizer) == 0


def test_short_text_is_one_part(tokenizer):
    assert split_tokens(words(5), tokenizer, size=10, overlap=2) == [words(5)]


def test_empty_text_has_no_parts(tokenizer):
    assert split_tokens("", tokenizer, size=10, overlap=2) == []


def test_windows_respect_size_and_overlap(tokenizer):
    parts = split_tokens(words(25), tokenizer, size=10, overlap=3)

    assert parts == [words(10, 0), words(10, 7), words(10, 14), words(4, 21)]
    for part in parts:
        assert count_tokens(part, tokenizer) <= 10
    for prev, nxt in pairwise(parts):
        assert prev.split()[-3:] == nxt.split()[:3]


def test_no_part_lies_entirely_within_the_overlap(tokenizer):
    # 17 tokens, step 7: windows start at 0 and 7; the second reaches the end, so no third.
    parts = split_tokens(words(17), tokenizer, size=10, overlap=3)
    assert parts == [words(10, 0), words(10, 7)]


def test_parts_are_exact_substrings(tokenizer):
    text = "Alpha  beta,\n\tgamma   delta epsilon\n\nzeta"
    for part in split_tokens(text, tokenizer, size=3, overlap=1):
        assert part in text
        assert part == part.strip()


def test_every_token_is_covered(tokenizer):
    text = words(53)
    parts = split_tokens(text, tokenizer, size=8, overlap=2)
    covered = {w for part in parts for w in part.split()}
    assert covered == set(text.split())


@pytest.mark.parametrize(("size", "overlap"), [(10, 10), (10, 11), (10, -1)])
def test_invalid_overlap(tokenizer, size, overlap):
    with pytest.raises(ValueError):
        split_tokens(words(5), tokenizer, size=size, overlap=overlap)
