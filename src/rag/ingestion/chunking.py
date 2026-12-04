"""Chunking utilities."""

import uuid

from langchain_core.documents import Document

from rag.models import Parent


def build_chunks(parent: Parent, texts: list[str]) -> list[Document]:
    """Wraps texts into chunks that point to their parent.

    Args:
        parent: The parent of the chunks.
        texts: Chunk texts in order.

    Returns:
        Documents with deterministic ids, the parent's metadata and `chunk_index`.
    """
    return [
        Document(
            id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{parent.id}|{index}")),
            page_content=text,
            metadata={**parent.metadata, "chunk_index": index},
        )
        for index, text in enumerate(texts)
    ]
