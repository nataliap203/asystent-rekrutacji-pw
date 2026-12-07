"""End to end: ingest into an in-memory Qdrant, then retrieve whole parents."""

from pathlib import Path

import pytest
from conftest import word_lemmatize
from langchain_core.embeddings import Embeddings
from qdrant_client import QdrantClient, models

from rag.config import Settings
from rag.ingestion.pipeline import ingest
from rag.models import Reference
from rag.retrieval import ParentRetriever
from rag.store import collection_names, ensure_collections, match

KONTAKTY = """\
## Dziekanat
Dziekanat jest otwarty od poniedziałku do piątku. Telefon dziekanatu 22 111 22 33.

## Akademik
Wnioski o miejsce w akademiku składa się w systemie USOS po przyjęciu na studia.
"""

PROGI = """\
kierunek,prog
Informatyka,180
Mechatronika,150
Architektura,140
"""


@pytest.fixture
def docs(tmp_path: Path) -> Path:
    (tmp_path / "Kontakty.md").write_text(KONTAKTY, encoding="utf-8")
    (tmp_path / "Progi.csv").write_text(PROGI, encoding="utf-8")
    return tmp_path


@pytest.fixture
def client() -> QdrantClient:
    return QdrantClient(location=":memory:")


@pytest.fixture
def run_ingest(client, embeddings, tokenizer, lemmatize, settings: Settings):
    # Section mode for MD, and a non-server URL so no payload indexes are created.
    chunking = settings.chunking.model_copy(update={"md_whole_file_tokens": 1})
    test_settings = settings.model_copy(update={"chunking": chunking, "qdrant_url": ":memory:"})

    def run(paths: list[Path], **kwargs):
        return ingest(
            paths,
            test_settings,
            collection="test",
            client=client,
            embeddings=embeddings,
            tokenizer=tokenizer,
            lemmatize=lemmatize,
            **kwargs,
        )

    return run


def retriever(client, embeddings, k: int = 3, **kwargs) -> ParentRetriever:
    chunks_name, parents_name = collection_names("test")
    return ParentRetriever(
        client=client,
        embeddings=embeddings,
        chunks_collection=chunks_name,
        parents_collection=parents_name,
        k=k,
        lemmatize=word_lemmatize,
        **kwargs,
    )


class ConstantEmbeddings(Embeddings):
    """Same vector for every text: dense search cannot tell documents apart."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embeds documents."""
        return [[1.0, 0.0] for _ in texts]

    def embed_query(self, text: str) -> list[float]:
        """Embeds a query."""
        return [1.0, 0.0]


def count(client: QdrantClient) -> tuple[int, int]:
    return tuple(client.count(name).count for name in collection_names("test"))


def test_ingest_stats(run_ingest, docs, client):
    stats = run_ingest([docs])

    assert stats["files"] == 2
    assert stats["parents"] == 3  # two MD sections + one CSV block
    assert stats["chunks"] == 5  # two MD sections + three CSV rows
    assert count(client) == (5, 3)


def test_returns_the_matching_parent_first(run_ingest, docs, client, embeddings):
    run_ingest([docs])

    top = retriever(client, embeddings).invoke("Jaki jest telefon do dziekanatu?")[0]

    ref = Reference.from_dict(top.metadata["reference"])
    assert ref.ids == ["Kontakty.md#Dziekanat"]
    assert top.page_content.startswith("Dziekanat\n\n## Dziekanat")
    assert "22 111 22 33" in top.metadata["matched_chunk"]


def test_returns_whole_parent_for_a_row_match(run_ingest, docs, client, embeddings):
    run_ingest([docs])

    top = retriever(client, embeddings).invoke("Mechatronika próg")[0]

    assert Reference.from_dict(top.metadata["reference"]).ids == ["Progi.csv#r1-3"]
    assert "Mechatronika" in top.metadata["matched_chunk"]
    assert "Informatyka,180" in top.page_content  # the whole block, not just the row


def test_parents_are_distinct_and_limited_by_k(run_ingest, docs, client, embeddings):
    run_ingest([docs])

    results = retriever(client, embeddings, k=2).invoke("próg Informatyka Mechatronika")

    assert len(results) == 2
    assert len({d.id for d in results}) == 2
    scores = [d.metadata["score"] for d in results]
    assert scores == sorted(scores, reverse=True)


def test_source_filter(run_ingest, docs, client, embeddings):
    run_ingest([docs])

    only_md = models.Filter(must=[match("metadata.source", "Kontakty.md")])
    results = retriever(client, embeddings, query_filter=only_md).invoke("Informatyka próg")

    assert results
    assert {d.metadata["source"] for d in results} == {"Kontakty.md"}


def test_reingest_is_idempotent(run_ingest, docs, client):
    run_ingest([docs])
    run_ingest([docs])
    assert count(client) == (5, 3)


def test_changed_file_drops_stale_points(run_ingest, docs, client, embeddings):
    run_ingest([docs])
    (docs / "Kontakty.md").write_text("## Dziekanat\nNowe godziny otwarcia.\n", encoding="utf-8")
    run_ingest([docs])

    assert count(client) == (4, 2)
    sections = {
        Reference.from_dict(d.metadata["reference"]).section
        for d in retriever(client, embeddings, k=5).invoke("akademik USOS")
    }
    assert "Akademik" not in sections


def test_prune_removes_files_outside_paths(run_ingest, docs, client):
    run_ingest([docs])
    run_ingest([docs / "Progi.csv"], prune=True)
    assert count(client) == (3, 1)


def test_without_prune_other_files_stay(run_ingest, docs, client):
    run_ingest([docs])
    run_ingest([docs / "Progi.csv"])
    assert count(client) == (5, 3)


def test_dense_mode_matches_hybrid_on_easy_query(run_ingest, docs, client, embeddings):
    run_ingest([docs])

    for mode in ("dense", "hybrid"):
        top = retriever(client, embeddings, search_mode=mode).invoke("telefon dziekanatu")[0]
        assert Reference.from_dict(top.metadata["reference"]).ids == ["Kontakty.md#Dziekanat"]


def test_hybrid_finds_exact_term_that_dense_misses(docs, client, tokenizer, settings):
    chunking = settings.chunking.model_copy(update={"md_whole_file_tokens": 1})
    test_settings = settings.model_copy(update={"chunking": chunking, "qdrant_url": ":memory:"})
    constant = ConstantEmbeddings()
    ingest(
        [docs / "Kontakty.md"],
        test_settings,
        collection="test",
        client=client,
        embeddings=constant,
        tokenizer=tokenizer,
        lemmatize=word_lemmatize,
    )

    hybrid = retriever(client, constant, k=1, search_mode="hybrid").invoke("USOS")[0]

    assert Reference.from_dict(hybrid.metadata["reference"]).ids == ["Kontakty.md#Akademik"]


def test_query_without_terms_falls_back_to_dense(run_ingest, docs, client, embeddings):
    run_ingest([docs])
    assert retriever(client, embeddings).invoke("???")  # no BM25 terms, still answers


def prefer(word: str):
    """Fake reranker: texts containing `word` score 1, the rest 0."""
    seen: list[list[str]] = []

    def rerank(question: str, texts: list[str]) -> list[float]:
        seen.append(texts)
        return [1.0 if word in text else 0.0 for text in texts]

    rerank.seen = seen  # ty: ignore[unresolved-attribute]
    return rerank


def test_reranker_reorders_and_keeps_k(run_ingest, docs, client, embeddings):
    run_ingest([docs])
    reranker = prefer("USOS")

    results = retriever(
        client, embeddings, k=1, reranker=reranker, rerank_candidates=3, rerank_input="parent"
    ).invoke("Jaki jest telefon do dziekanatu?")

    assert len(reranker.seen[0]) == 3  # candidates, not k
    assert len(results) == 1
    top = results[0]
    assert Reference.from_dict(top.metadata["reference"]).ids == ["Kontakty.md#Akademik"]
    assert top.metadata["score"] == 1.0
    assert "retrieval_score" in top.metadata


def csv_top(client, embeddings, chunks_per_parent: int):
    """Reranks by chunks, preferring the Architektura row while the query names Informatyka."""
    reranker = prefer("Architektura")
    results = retriever(
        client,
        embeddings,
        k=3,
        reranker=reranker,
        rerank_input="chunk",
        rerank_chunks_per_parent=chunks_per_parent,
    ).invoke("Informatyka próg")
    csv = next(d for d in results if d.metadata["source"] == "Progi.csv")
    return csv, reranker.seen[0]


def test_reranker_scores_several_chunks_per_parent(run_ingest, docs, client, embeddings):
    run_ingest([docs])

    csv, seen = csv_top(client, embeddings, chunks_per_parent=3)

    assert all(text != csv.page_content for text in seen)  # chunks, not parents
    assert csv.metadata["score"] == 1.0  # best of its chunks
    assert "Architektura" in csv.metadata["matched_chunk"]  # points to the reranked best


def test_reranker_with_one_chunk_sees_only_the_search_best(run_ingest, docs, client, embeddings):
    run_ingest([docs])

    csv, _ = csv_top(client, embeddings, chunks_per_parent=1)

    assert "Informatyka" in csv.metadata["matched_chunk"]
    assert csv.metadata["score"] == 0.0


def test_collection_without_bm25_is_rejected(client, settings):
    chunks_name, _ = collection_names("test")
    client.create_collection(
        chunks_name, vectors_config=models.VectorParams(size=4, distance=models.Distance.COSINE)
    )

    with pytest.raises(RuntimeError, match="--recreate"):
        ensure_collections(client, settings, "test", dim=4)
