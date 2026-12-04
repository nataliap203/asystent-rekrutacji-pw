"""Ingest: files -> parents and chunks -> embeddings -> persistent store.

Writes are idempotent: points have deterministic ids, so a repeated ingest overwrites documents
instead of duplicating them, and stale points of a changed file are deleted.
Files not given in a run stay in the store (unless `prune=True`).
"""

import logging
import time
from collections import Counter
from pathlib import Path
from typing import Any

from langchain_core.embeddings import Embeddings
from qdrant_client import QdrantClient
from tokenizers import Tokenizer

from rag.bm25 import Lemmatizer, bm25_document, morfeusz_lemmatize
from rag.config import Settings
from rag.embeddings import build_embeddings
from rag.ingestion.loaders import LOADERS, load_document
from rag.store import (
    collection_names,
    delete_missing_sources,
    delete_stale,
    ensure_collections,
    get_client,
    upsert_chunks,
    upsert_parents,
)
from rag.tokens import load_tokenizer

log = logging.getLogger(__name__)


def discover_files(paths: list[Path]) -> list[Path]:
    """Expands directories into supported files (recursively, sorted).

    The file name identifies a document in the store (`source` and point ids), so it must be
    unique. Missing paths are skipped with a warning.

    Args:
        paths: Files and directories.

    Returns:
        Supported files.

    Raises:
        RuntimeError: If an explicitly given file has an unsupported extension or two files
            share a name.
    """
    files: list[Path] = []
    for path in paths:
        if path.is_dir():
            files += sorted(f for f in path.rglob("*") if f.suffix.lower() in LOADERS)
        elif not path.exists():
            log.warning("Skipping missing file: %s", path)
        elif path.suffix.lower() not in LOADERS:
            raise RuntimeError(f"Unsupported format: {path} (supported: {', '.join(LOADERS)})")
        else:
            files.append(path)

    duplicates = [name for name, count in Counter(f.name for f in files).items() if count > 1]
    if duplicates:
        raise RuntimeError(f"Duplicate file names: {', '.join(duplicates)}")
    return files


def ingest(
    paths: list[Path],
    settings: Settings,
    collection: str | None = None,
    recreate: bool = False,
    prune: bool = False,
    *,
    client: QdrantClient | None = None,
    embeddings: Embeddings | None = None,
    tokenizer: Tokenizer | None = None,
    lemmatize: Lemmatizer = morfeusz_lemmatize,
) -> dict[str, Any]:
    """Loads, embeds and stores documents (dense vectors and BM25 sparse vectors).

    Args:
        paths: Files and directories to ingest.
        settings: Application settings.
        collection: Base collection name; defaults to `settings.collection`.
        recreate: Delete the collections first and build them from scratch.
        prune: Delete documents not found among `paths`. Use only when `paths` covers
            everything that should stay in the store.
        client: Qdrant client; built from settings if None (injectable for tests).
        embeddings: Embedding model; built from settings if None.
        tokenizer: Tokenizer; loaded if None.
        lemmatize: Turns text into BM25 terms; must match the one used by retrieval.

    Returns:
        Statistics with keys `collection`, `files`, `parents`, `chunks`, `embed_s`, `total_s`.

    Raises:
        RuntimeError: If no documents are found or the collections do not match the model.
        ValueError: If a file is malformed.
    """
    collection = collection or settings.collection
    t0 = time.perf_counter()
    files = discover_files(paths)
    if not files:
        raise RuntimeError(f"No documents to ingest in: {[str(p) for p in paths]}")

    client = client or get_client(settings.qdrant_url)
    embeddings = embeddings or build_embeddings(settings)
    tokenizer = tokenizer or load_tokenizer(settings.chunking.tokenizer)

    # A probe call checks the embedding server before anything is parsed or deleted.
    dim = len(embeddings.embed_documents(["dimension"])[0])
    ensure_collections(client, settings, collection, dim, recreate)
    chunks_name, parents_name = collection_names(collection)

    parent_count = chunk_count = 0
    embed_s = 0.0
    for path in files:
        parents, chunks = load_document(path, tokenizer, settings.chunking)

        t1 = time.perf_counter()
        vectors = embeddings.embed_documents([c.page_content for c in chunks]) if chunks else []
        embed_s += time.perf_counter() - t1
        sparse_vectors = [
            bm25_document(c.page_content, lemmatize, settings.bm25_avg_len) for c in chunks
        ]

        # Write the new version first, then delete stale points. This is not a transaction:
        # after an interrupted write, run ingest again.
        upsert_parents(client, parents_name, parents)
        upsert_chunks(client, chunks_name, chunks, vectors, sparse_vectors, settings.embed_model)
        delete_stale(client, chunks_name, path.name, [str(c.id) for c in chunks])
        delete_stale(client, parents_name, path.name, [p.id for p in parents])

        log.info("%s: %d parents, %d chunks", path.name, len(parents), len(chunks))
        parent_count += len(parents)
        chunk_count += len(chunks)

    if prune:
        delete_missing_sources(client, (chunks_name, parents_name), [f.name for f in files])

    return {
        "collection": collection,
        "files": len(files),
        "parents": parent_count,
        "chunks": chunk_count,
        "embed_s": round(embed_s, 2),
        "total_s": round(time.perf_counter() - t0, 2),
    }
