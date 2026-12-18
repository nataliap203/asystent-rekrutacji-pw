"""Chunking utilities."""

import uuid

from langchain_core.documents import Document
from tokenizers import Tokenizer

from rag.models import Parent
from rag.tokens import count_tokens, split_tokens


def pack_units(units: list[str], tokenizer: Tokenizer, size: int) -> list[str]:
    """Joins consecutive units (paragraphs, table rows) into texts of up to `size` tokens.

    A unit is never split unless it alone exceeds the limit.

    Args:
        units: Texts in order.
        tokenizer: Tokenizer of the embedding model.
        size: Maximum number of tokens in one text.

    Returns:
        The joined texts; units are separated by a newline.
    """
    texts: list[str] = []
    current = ""
    for unit in units:
        candidate = f"{current}\n{unit}" if current else unit
        if count_tokens(candidate, tokenizer) <= size:
            current = candidate
            continue
        if current:
            texts.append(current)
        *full, current = split_tokens(unit, tokenizer, size, overlap=0) or [""]
        texts += full
    return [*texts, current] if current else texts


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
