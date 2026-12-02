"""Persistent Qdrant store: chunks with vectors and parents without vectors, in two collections.

`QDRANT_URL` can be:
- `http://localhost:6333` - a Qdrant server (docker compose up),
- `local:./.qdrant`       - embedded mode: data in a directory, no Docker (one process at a time),
- `:memory:`              - in memory (tests).

Point payloads have the LangChain layout `{"page_content": ..., "metadata": {...}}`.
"""

import atexit
from functools import cache

from langchain_core.documents import Document
from qdrant_client import QdrantClient, models

from rag.config import Settings
from rag.models import Page

UPSERT_BATCH = 256


@cache
def get_client(url: str) -> QdrantClient:
    """Returns one shared client per address (local mode locks its data directory).

    Args:
        url: `QDRANT_URL` value: a server URL, `local:<path>` or `:memory:`.

    Returns:
        A Qdrant client, closed automatically at interpreter exit.
    """
    if url == ":memory:":
        client = QdrantClient(location=":memory:")
    elif url.startswith("local:"):
        client = QdrantClient(path=url.removeprefix("local:"))
    else:
        client = QdrantClient(url=url, timeout=10)
    atexit.register(client.close)  # tryb lokalny zapisuje dane i zwalnia blokadę
    return client


def collection_names(collection: str) -> tuple[str, str]:
    """Builds the collection names for a base name.

    Args:
        collection: Base collection name.

    Returns:
        A `(chunks, pages)` pair, e.g. `("docs_chunks", "docs_pages")`.
    """
    return f"{collection}_chunks", f"{collection}_pages"


def match(key: str, value: str) -> models.FieldCondition:
    """Builds an exact-match payload condition.

    Args:
        key: Payload key, e.g. `"metadata.source"`.
        value: Required value.

    Returns:
        The filter condition.
    """
    return models.FieldCondition(key=key, match=models.MatchValue(value=value))


def ensure_collections(
    client: QdrantClient, settings: Settings, collection: str, dim: int, recreate: bool = False
) -> None:
    """Creates missing collections and checks that existing ones match the embedding model.

    Args:
        client: Qdrant client.
        settings: Settings; `embed_model` and `qdrant_url` are used.
        collection: Base collection name.
        dim: Dimension of the embedding vectors.
        recreate: Delete both collections first and build them from scratch.

    Raises:
        RuntimeError: If the chunk collection has another vector size or contains vectors of
            another embedding model.
    """
    chunks_name, pages_name = collection_names(collection)
    if recreate:
        for name in (chunks_name, pages_name):
            if client.collection_exists(name):
                client.delete_collection(name)

    if not client.collection_exists(chunks_name):
        client.create_collection(
            chunks_name,
            vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE),
        )
    else:
        vectors = client.get_collection(chunks_name).config.params.vectors
        size = vectors.size if isinstance(vectors, models.VectorParams) else None
        other_model = client.count(
            chunks_name,
            count_filter=models.Filter(
                must_not=[match("metadata.embed_model", settings.embed_model)]
            ),
        ).count
        if size != dim or other_model:
            raise RuntimeError(
                f"Kolekcja {chunks_name!r} nie pasuje do EMBED_MODEL={settings.embed_model!r}. "
                "Uruchom ingest z --recreate."
            )

    # Rodziców pobieramy tylko po id, więc ta kolekcja nie ma wektorów.
    if not client.collection_exists(pages_name):
        client.create_collection(pages_name, vectors_config={})

    # Indeksy payloadu działają tylko na serwerze; tryb lokalny filtruje bez nich.
    if settings.qdrant_url.startswith(("http://", "https://")):
        client.create_payload_index(
            chunks_name, "metadata.page_id", models.PayloadSchemaType.KEYWORD
        )
        for name in (chunks_name, pages_name):
            client.create_payload_index(name, "metadata.source", models.PayloadSchemaType.KEYWORD)


def upsert_pages(client: QdrantClient, collection: str, pages: list[Page]) -> None:
    """Writes parents (without vectors), overwriting points with the same id.

    Args:
        client: Qdrant client.
        collection: Name of the parents collection.
        pages: Parents to write.
    """
    points = [
        models.PointStruct(
            id=page.id,
            vector={},
            payload={"page_content": page.markdown, "metadata": page.metadata},
        )
        for page in pages
    ]
    for i in range(0, len(points), UPSERT_BATCH):
        client.upsert(collection, points=points[i : i + UPSERT_BATCH])


def upsert_chunks(
    client: QdrantClient,
    collection: str,
    chunks: list[Document],
    vectors: list[list[float]],
    embed_model: str,
) -> None:
    """Writes chunks with their vectors, overwriting points with the same id.

    Args:
        client: Qdrant client.
        collection: Name of the chunks collection.
        chunks: Chunks to write; each must have an `id`.
        vectors: One vector per chunk, in the same order.
        embed_model: Model name stored in metadata, checked by `ensure_collections`.

    Raises:
        ValueError: If `chunks` and `vectors` differ in length.
    """
    points = [
        models.PointStruct(
            id=chunk.id,
            vector=vector,
            payload={
                "page_content": chunk.page_content,
                "metadata": {**chunk.metadata, "embed_model": embed_model},
            },
        )
        for chunk, vector in zip(chunks, vectors, strict=True)
    ]
    for i in range(0, len(points), UPSERT_BATCH):
        client.upsert(collection, points=points[i : i + UPSERT_BATCH])


def delete_stale(client: QdrantClient, collection: str, source: str, keep_ids: list[str]) -> None:
    """Deletes the points of a file that are not in its current version.

    Args:
        client: Qdrant client.
        collection: Collection to clean.
        source: File name (`metadata.source`).
        keep_ids: Ids of the current points; empty deletes all points of the file.
    """
    client.delete(
        collection,
        points_selector=models.FilterSelector(
            filter=models.Filter(
                must=[match("metadata.source", source)],
                must_not=[models.HasIdCondition(has_id=keep_ids)] if keep_ids else None,
            )
        ),
    )


def delete_missing_sources(
    client: QdrantClient, collections: tuple[str, str], keep: list[str]
) -> None:
    """Deletes documents whose file name is not in `keep`.

    Args:
        client: Qdrant client.
        collections: Collections to clean.
        keep: File names that stay in the store.
    """
    selector = models.FilterSelector(
        filter=models.Filter(
            must_not=[models.FieldCondition(key="metadata.source", match=models.MatchAny(any=keep))]
        )
    )
    for name in collections:
        client.delete(name, points_selector=selector)
