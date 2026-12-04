"""BM25 sparse vectors and the Morfeusz lemmatizer."""

import pytest
from conftest import word_lemmatize

from rag.bm25 import K1, bm25_document, bm25_query


def weights(text: str, avg_len: float = 4.0, **kwargs) -> list[float]:
    return sorted(bm25_document(text, word_lemmatize, avg_len, **kwargs).values)


def test_term_frequency_saturates():
    # Length equal to avg_len: weight = tf * (k1 + 1) / (tf + k1).
    _, once, twice = weights("a b c c")  # a and b once, c twice
    assert once == pytest.approx((K1 + 1) / (1 + K1))
    assert twice == pytest.approx(2 * (K1 + 1) / (2 + K1))
    assert twice < 2 * once


def test_longer_document_gets_lower_weights():
    short = bm25_document("rekrutacja", word_lemmatize, avg_len=4.0)
    long = bm25_document("rekrutacja a b c d e f g", word_lemmatize, avg_len=4.0)
    term = bm25_query("rekrutacja", word_lemmatize).indices[0]
    assert dict(zip(short.indices, short.values))[term] > dict(zip(long.indices, long.values))[term]


def test_no_length_normalization_when_b_is_zero():
    assert weights("x", b=0.0) == weights("x a b c d e f g", b=0.0)[:1]


def test_query_has_unit_weight_per_distinct_term():
    query = bm25_query("próg próg Informatyka", word_lemmatize)
    assert query.values == [1.0, 1.0]
    assert bm25_query("próg informatyka", word_lemmatize).indices == query.indices


def test_empty_text_gives_empty_vector():
    assert bm25_query("?!", word_lemmatize).indices == []
    assert bm25_document("", word_lemmatize, avg_len=4.0).indices == []


def test_morfeusz_lemmatizes_polish():
    pytest.importorskip("morfeusz2")
    from rag.bm25 import morfeusz_lemmatize

    lemmas = morfeusz_lemmatize("Termin rekrutacji na Informatykę (IIN): 30 czerwca.")
    assert {"rekrutacja", "informatyka", "iin", "30", "czerwiec"} <= set(lemmas)
    assert "(" not in lemmas and ":" not in lemmas
