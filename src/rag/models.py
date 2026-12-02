"""Data model: a parent (`Page`) and the chunks that point to it."""

import uuid
from dataclasses import dataclass

from langchain_core.documents import Document


@dataclass
class Page:
    """Parent of chunks; this is the text that goes into the LLM's context.

    Attributes:
        source: File name of the document.
        number: PDF: page (from 1) where the content starts; other formats: parent number
            (from 1).
        source_pages: PDF: all pages the content comes from; other formats: empty.
        markdown: Text of the parent.
        title: MD: heading path of the parent; CSV: table name; PDF: empty.
    """

    source: str
    number: int
    source_pages: list[int]
    markdown: str
    title: str = ""

    @property
    def id(self) -> str:
        """Deterministic UUID, unique across files."""
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{self.source}|{self.number}"))

    @property
    def metadata(self) -> dict:
        """Metadata stored with the parent and copied to each of its chunks."""
        return {
            "page_id": self.id,
            "source": self.source,
            "page": self.number,
            "source_pages": self.source_pages,
            "title": self.title,
        }


def build_chunks(page: Page, texts: list[str]) -> list[Document]:
    """Wraps texts into chunks that point to their parent.

    Args:
        page: The parent of the chunks.
        texts: Chunk texts in order.

    Returns:
        Documents with deterministic ids, the parent's metadata and `chunk_index`.
    """
    return [
        Document(
            id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{page.id}|{index}")),
            page_content=text,
            metadata={**page.metadata, "chunk_index": index},
        )
        for index, text in enumerate(texts)
    ]
