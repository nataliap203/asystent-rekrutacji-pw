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
    upsert_pages,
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
            log.warning("Pomijam brakujący plik: %s", path)
        elif path.suffix.lower() not in LOADERS:
            raise RuntimeError(f"Nieobsługiwany format: {path} (obsługiwane: {', '.join(LOADERS)})")
        else:
            files.append(path)

    duplicates = [name for name, count in Counter(f.name for f in files).items() if count > 1]
    if duplicates:
        raise RuntimeError(f"Powtórzone nazwy plików: {', '.join(duplicates)}")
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
) -> dict[str, Any]:
    """Loads, embeds and stores documents.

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

    Returns:
        Statistics with keys `collection`, `files`, `pages`, `chunks`, `embed_s`, `total_s`.

    Raises:
        RuntimeError: If no documents are found or the collections do not match the model.
        ValueError: If a file is malformed.
    """
    collection = collection or settings.collection
    t0 = time.perf_counter()
    files = discover_files(paths)
    if not files:
        raise RuntimeError(f"Brak dokumentów do zaindeksowania w: {[str(p) for p in paths]}")

    client = client or get_client(settings.qdrant_url)
    embeddings = embeddings or build_embeddings(settings)
    tokenizer = tokenizer or load_tokenizer()

    # Próbne wywołanie sprawdza serwer embeddingów, zanim cokolwiek sparsujemy lub usuniemy.
    dim = len(embeddings.embed_documents(["wymiar"])[0])
    ensure_collections(client, settings, collection, dim, recreate)
    chunks_name, pages_name = collection_names(collection)

    page_count = chunk_count = 0
    embed_s = 0.0
    for path in files:
        pages, chunks = load_document(path, tokenizer)

        t1 = time.perf_counter()
        vectors = embeddings.embed_documents([c.page_content for c in chunks]) if chunks else []
        embed_s += time.perf_counter() - t1

        # Najpierw zapis nowej wersji, potem usunięcie nieaktualnych punktów. To nie jest
        # transakcja: po przerwanym zapisie uruchom ingest ponownie.
        upsert_pages(client, pages_name, pages)
        upsert_chunks(client, chunks_name, chunks, vectors, settings.embed_model)
        delete_stale(client, chunks_name, path.name, [str(c.id) for c in chunks])
        delete_stale(client, pages_name, path.name, [p.id for p in pages])

        log.info("%s: %d rodziców, %d chunków", path.name, len(pages), len(chunks))
        page_count += len(pages)
        chunk_count += len(chunks)

    if prune:
        delete_missing_sources(client, (chunks_name, pages_name), [f.name for f in files])

    return {
        "collection": collection,
        "files": len(files),
        "pages": page_count,
        "chunks": chunk_count,
        "embed_s": round(embed_s, 2),
        "total_s": round(time.perf_counter() - t0, 2),
    }
