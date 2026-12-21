"""Persistent Qdrant store: chunks with vectors and parents without vectors, in two collections.

`QDRANT_URL` can be:
- `http://localhost:6333` - a Qdrant server (docker compose up),
- `local:./.qdrant`       - embedded mode: data in a directory, no Docker (one process at a time),
- `:memory:`              - in memory (tests).

Point payloads have the LangChain layout `{"page_content": ..., "metadata": {...}}`.
"""

import atexit
from collections.abc import Sequence
from functools import cache

from langchain_core.documents import Document
from qdrant_client import QdrantClient, models

from rag.config import Settings
from rag.models import Parent

UPSERT_BATCH = 256
DENSE = "dense"  # name of the embedding vector of a chunk
SPARSE = "bm25"  # name of the BM25 sparse vector of a chunk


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
    atexit.register(client.close)  # local mode flushes data and releases its lock
    return client


def collection_names(collection: str) -> tuple[str, str]:
    """Builds the collection names for a base name.

    Args:
        collection: Base collection name.

    Returns:
        A `(chunks, parents)` pair, e.g. `("docs_chunks", "docs_parents")`.
    """
    return f"{collection}_chunks", f"{collection}_parents"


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
    chunks_name, parents_name = collection_names(collection)
    if recreate:
        for name in (chunks_name, parents_name):
            if client.collection_exists(name):
                client.delete_collection(name)

    if not client.collection_exists(chunks_name):
        client.create_collection(
            chunks_name,
            vectors_config={DENSE: models.VectorParams(size=dim, distance=models.Distance.COSINE)},
            sparse_vectors_config={SPARSE: models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )
    else:
        params = client.get_collection(chunks_name).config.params
        if not isinstance(params.vectors, dict) or SPARSE not in (params.sparse_vectors or {}):
            raise RuntimeError(
                f"Collection {chunks_name!r} has no {DENSE!r}/{SPARSE!r} vectors "
                "(created before hybrid search). Run ingest with --recreate."
            )
        dense = params.vectors.get(DENSE)
        other_model = client.count(
            chunks_name,
            count_filter=models.Filter(
                must_not=[match("metadata.embed_model", settings.embed_model)]
            ),
        ).count
        if dense is None or dense.size != dim or other_model:
            raise RuntimeError(
                f"Collection {chunks_name!r} does not match EMBED_MODEL={settings.embed_model!r}. "
                "Run ingest with --recreate."
            )

    # Parents are fetched only by id, so this collection has no vectors.
    if not client.collection_exists(parents_name):
        client.create_collection(parents_name, vectors_config={})

    # Payload indexes work only on a server; local mode filters without them.
    if settings.qdrant_url.startswith(("http://", "https://")):
        client.create_payload_index(
            chunks_name, "metadata.parent_id", models.PayloadSchemaType.KEYWORD
        )
        for name in (chunks_name, parents_name):
            client.create_payload_index(name, "metadata.source", models.PayloadSchemaType.KEYWORD)


def upsert_parents(client: QdrantClient, collection: str, parents: list[Parent]) -> None:
    """Writes parents (without vectors), overwriting points with the same id.

    Args:
        client: Qdrant client.
        collection: Name of the parents collection.
        parents: Parents to write.
    """
    points = [
        models.PointStruct(
            id=parent.id,
            vector={},
            payload={"page_content": parent.markdown, "metadata": parent.metadata},
        )
        for parent in parents
    ]
    for i in range(0, len(points), UPSERT_BATCH):
        client.upsert(collection, points=points[i : i + UPSERT_BATCH])


def fetch_parents(client: QdrantClient, collection: str) -> list[Document]:
    """Reads all parents from the store.

    Args:
        client: Qdrant client.
        collection: Name of the parents collection.

    Returns:
        Parents in the same form as from `ParentRetriever`, without the match details.
    """
    documents: list[Document] = []
    offset = None
    while True:
        points, offset = client.scroll(
            collection, limit=UPSERT_BATCH, offset=offset, with_payload=True
        )
        for point in points:
            payload = point.payload or {}
            documents.append(
                Document(
                    id=str(point.id),
                    page_content=payload["page_content"],
                    metadata=payload["metadata"],
                )
            )
        if offset is None:
            return documents


def fetch_parents_by_ids(
    client: QdrantClient, collection: str, reference_ids: Sequence[str]
) -> list[Document]:
    """Reads the parents that contain given PDF pages.

    Args:
        client: Qdrant client.
        collection: Name of the parents collection.
        reference_ids: Page identifiers in `Reference.ids` format, e.g. `"file.pdf#p20"`.
            Identifiers of other formats (no `#p<n>` suffix) are ignored.

    Returns:
        Distinct parents in the order they are found; a page missing in the store gives nothing.
    """
    pages: dict[str, list[int]] = {}
    for reference_id in reference_ids:
        source, _, locator = reference_id.rpartition("#p")
        if source and locator.isdigit():
            pages.setdefault(source, []).append(int(locator))

    found: dict[str, Document] = {}
    for source, numbers in pages.items():
        points, _ = client.scroll(
            collection,
            scroll_filter=models.Filter(
                must=[
                    match("metadata.source", source),
                    models.FieldCondition(
                        key="metadata.reference.pages", match=models.MatchAny(any=numbers)
                    ),
                ]
            ),
            limit=UPSERT_BATCH,
            with_payload=True,
        )
        for point in points:
            payload = point.payload or {}
            found[str(point.id)] = Document(
                id=str(point.id),
                page_content=payload["page_content"],
                metadata=payload["metadata"],
            )
    return list(found.values())


def fetch_source_parents(client: QdrantClient, collection: str, source: str) -> list[Document]:
    """Reads all parents of one file.

    Args:
        client: Qdrant client.
        collection: Name of the parents collection.
        source: File name (`metadata.source`).

    Returns:
        The parents of the file, in no particular order.
    """
    points, _ = client.scroll(
        collection,
        scroll_filter=models.Filter(must=[match("metadata.source", source)]),
        limit=10_000,
        with_payload=True,
    )
    return [
        Document(
            id=str(point.id),
            page_content=(point.payload or {})["page_content"],
            metadata=(point.payload or {})["metadata"],
        )
        for point in points
    ]


def upsert_chunks(
    client: QdrantClient,
    collection: str,
    chunks: list[Document],
    vectors: list[list[float]],
    sparse_vectors: list[models.SparseVector],
    embed_model: str,
) -> None:
    """Writes chunks with their dense and BM25 vectors, overwriting points with the same id.

    Args:
        client: Qdrant client.
        collection: Name of the chunks collection.
        chunks: Chunks to write; each must have an `id`.
        vectors: One embedding per chunk, in the same order.
        sparse_vectors: One BM25 vector per chunk, in the same order.
        embed_model: Model name stored in metadata, checked by `ensure_collections`.

    Raises:
        ValueError: If `chunks`, `vectors` and `sparse_vectors` differ in length.
    """
    points = [
        models.PointStruct(
            id=chunk.id,  # ty: ignore[invalid-argument-type]
            vector={DENSE: vector, SPARSE: sparse},
            payload={
                "page_content": chunk.page_content,
                "metadata": {**chunk.metadata, "embed_model": embed_model},
            },
        )
        for chunk, vector, sparse in zip(chunks, vectors, sparse_vectors, strict=True)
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
