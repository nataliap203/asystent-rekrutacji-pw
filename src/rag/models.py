"""Data model: a parent, the reference to where it comes from, and the chunks that point to it."""

import uuid
from dataclasses import asdict, dataclass
from typing import Any

from langchain_core.documents import Document


@dataclass(frozen=True)
class Reference:
    """Where a parent comes from in its source file; used for citations and evaluation.

    Exactly one locator is set, depending on the format; none of them means the whole file.

    Attributes:
        source: File name of the document.
        pages: PDF: all pages (from 1) the content comes from.
        section: MD: heading path of the parent, e.g. `"AAA > BBB"`; empty for the whole file.
        rows: CSV: first and last data row (from 1, header excluded) of the block.
    """

    source: str
    pages: tuple[int, ...] = ()
    section: str = ""
    rows: tuple[int, int] | None = None

    @property
    def ids(self) -> list[str]:
        """Identifiers in the golden-set format: `file#p3`, `file#AAA > BBB`, `file#w12-30`.

        A PDF parent spanning several pages gets one identifier per page.
        """
        if self.pages:
            return [f"{self.source}#p{page}" for page in self.pages]
        if self.rows:
            return [f"{self.source}#w{self.rows[0]}-{self.rows[1]}"]
        if self.section:
            return [f"{self.source}#{self.section}"]
        return [self.source]

    @property
    def label(self) -> str:
        """Description for the user, e.g. `"file.pdf, s. 3–4"`."""
        if self.pages:
            first, last = self.pages[0], self.pages[-1]
            return (
                f"{self.source}, s. {first}"
                if first == last
                else f"{self.source}, s. {first}–{last}"
            )
        if self.rows:
            first, last = self.rows
            return (
                f"{self.source}, w. {first}"
                if first == last
                else f"{self.source}, w. {first}–{last}"
            )
        if self.section:
            return f"{self.source}, {self.section}"
        return self.source

    def to_dict(self) -> dict[str, Any]:
        """Payload form, stored in Qdrant."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Reference:  # ty: ignore[unresolved-reference]
        """Rebuilds a reference from its payload form (Qdrant returns lists, not tuples).

        Args:
            data: Result of `to_dict`, possibly after a JSON round trip.

        Returns:
            The reference.
        """
        rows = data.get("rows")
        return cls(
            source=data["source"],
            pages=tuple(data.get("pages") or ()),
            section=data.get("section") or "",
            rows=(rows[0], rows[1]) if rows else None,
        )


@dataclass
class Parent:
    """Parent of chunks; this is the text that goes into the LLM's context.

    Attributes:
        ref: Where the parent comes from.
        number: Ordinal of the parent in its file (PDF: page where the content starts);
            used only for the id.
        markdown: Text of the parent.
    """

    ref: Reference
    number: int
    markdown: str

    @property
    def id(self) -> str:
        """Deterministic UUID, unique across files."""
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{self.ref.source}|{self.number}"))

    @property
    def metadata(self) -> dict:
        """Metadata stored with the parent and copied to each of its chunks.

        `source` is duplicated at the top level for payload filters and indexes.
        """
        return {
            "parent_id": self.id,
            "source": self.ref.source,
            "reference": self.ref.to_dict(),
        }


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
