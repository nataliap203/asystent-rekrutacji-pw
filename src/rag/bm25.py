"""BM25 sparse vectors on Polish lemmas (Morfeusz 2) for hybrid search in Qdrant.

Documents get the BM25 term-frequency part, `tf * (k1 + 1) / (tf + k1 * (1 - b + b * len / avg_len))`;
queries get weight 1 per lemma. Qdrant multiplies by IDF (`Modifier.IDF` on the sparse vector),
so the dot product of the two is the full BM25 score.
"""

import zlib
from collections import Counter
from collections.abc import Callable
from functools import cache

from qdrant_client import models

Lemmatizer = Callable[[str], list[str]]
"""Turns a text into a list of normalized terms (one per word, in order)."""

K1 = 1.2
B = 0.75

# Morfeusz tags that carry no searchable meaning: punctuation and the agglutinative
# "-em/-ś" of past-tense verbs ("miałem" = "miał" + "em").
_SKIPPED_TAGS = ("interp", "aglt")


@cache
def _morfeusz():
    import morfeusz2  # imported lazily: loading the dictionary takes a moment

    return morfeusz2.Morfeusz(generate=False)


def morfeusz_lemmatize(text: str) -> list[str]:
    """Lemmatizes Polish text with Morfeusz 2.

    Each segment of the text gives its lemmas (lowercased, homonym suffixes like `zamek:s1`
    removed); an ambiguous word gives each of its distinct lemmas once. Unknown words (`ign`)
    and numbers stay as written, lowercased; punctuation is dropped.

    Args:
        text: Any text.

    Returns:
        Lemmas in text order.
    """
    lemmas_by_segment: dict[tuple[int, int], list[str]] = {}
    for start, end, (_orth, lemma, tag, *_rest) in _morfeusz().analyse(text):
        if tag.split(":", 1)[0] in _SKIPPED_TAGS:
            continue
        lemma = lemma.split(":", 1)[0].lower()
        segment = lemmas_by_segment.setdefault((start, end), [])
        if lemma and lemma not in segment:
            segment.append(lemma)
    return [lemma for _, lemmas in sorted(lemmas_by_segment.items()) for lemma in lemmas]


def _term_id(term: str) -> int:
    # Stable across processes (unlike hash()), non-negative 31-bit for Qdrant sparse indices.
    return zlib.crc32(term.encode()) & 0x7FFFFFFF


def _sparse(weights: dict[int, float]) -> models.SparseVector:
    indices = sorted(weights)
    return models.SparseVector(indices=indices, values=[weights[i] for i in indices])


def bm25_document(
    text: str, lemmatize: Lemmatizer, avg_len: float, k1: float = K1, b: float = B
) -> models.SparseVector:
    """Builds the BM25 document vector (term-frequency part) of a chunk.

    Args:
        text: Chunk text.
        lemmatize: Turns text into terms.
        avg_len: Average chunk length in terms, for length normalization.
        k1: Term-frequency saturation.
        b: Strength of length normalization (0 = none, 1 = full).

    Returns:
        A sparse vector; empty if the text has no terms.
    """
    counts = Counter(lemmatize(text))
    length = sum(counts.values())
    norm = k1 * (1 - b + b * length / avg_len)
    weights: dict[int, float] = {}
    for term, tf in counts.items():
        term_id = _term_id(term)  # a hash collision merges two terms
        weights[term_id] = weights.get(term_id, 0.0) + tf * (k1 + 1) / (tf + norm)
    return _sparse(weights)


def bm25_query(text: str, lemmatize: Lemmatizer) -> models.SparseVector:
    """Builds the BM25 query vector: weight 1 for each distinct term.

    Args:
        text: The question.
        lemmatize: Turns text into terms (the same as at ingest).

    Returns:
        A sparse vector; empty if the question has no terms.
    """
    return _sparse(dict.fromkeys(map(_term_id, lemmatize(text)), 1.0))
