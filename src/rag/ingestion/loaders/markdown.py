"""Markdown split by headings.

1. The parent is the whole file if it has at most `Chunking.md_whole_file_tokens` tokens.
   Otherwise it is a section down to `Chunking.md_parent_heading_level` together with its
   subsections.
2. Each section is split separately and every chunk gets its heading path as a prefix.
   The prefix does not count towards the chunk's token limit.
"""

import re
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path

from langchain_core.documents import Document
from tokenizers import Tokenizer

from rag.config import Chunking
from rag.ingestion.chunking import build_chunks
from rag.models import Parent, Reference
from rag.tokens import count_tokens, split_tokens

MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


@dataclass
class Section:
    """Part of a file from one heading to the next.

    Attributes:
        headings: `(level, title)` pairs from the top-level heading down to its own.
        text: Section text, including its own heading line.
    """

    headings: tuple[tuple[int, str], ...]
    text: str


def split_sections(text: str) -> list[Section]:
    """Splits Markdown at headings.

    Sections without content (a heading directly followed by another heading) are skipped.

    Args:
        text: Markdown text.

    Returns:
        Sections in document order.
    """
    sections: list[Section] = []
    headings: list[tuple[int, str]] = []
    lines: list[str] = []

    def flush() -> None:
        if any(line.strip() and not MD_HEADING.match(line) for line in lines):
            sections.append(Section(tuple(headings), "\n".join(lines).strip()))

    for line in text.splitlines():
        match = MD_HEADING.match(line)
        if match is None:
            lines.append(line)
            continue
        flush()
        level = len(match[1])
        headings = [h for h in headings if h[0] < level]
        headings.append((level, match[2].strip("*_ ")))
        lines = [line]
    flush()
    return sections


def breadcrumb(headings: tuple[tuple[int, str], ...], fallback: str) -> str:
    """Joins heading titles into a path.

    Args:
        headings: `(level, title)` pairs.
        fallback: Returned when there are no headings.

    Returns:
        Text like `"Studies > Deadlines > Second round"`.
    """
    return " > ".join(title for _, title in headings) or fallback


def parent_headings(section: Section, max_level: int) -> tuple[tuple[int, str], ...]:
    """Returns the section's headings down to `max_level`.

    Sections with equal results belong to the same parent.

    Args:
        section: A section.
        max_level: Deepest heading level that starts a new parent.

    Returns:
        The truncated heading path.
    """
    return tuple(h for h in section.headings if h[0] <= max_level)


def load_markdown(
    path: Path, tokenizer: Tokenizer, chunking: Chunking
) -> tuple[list[Parent], list[Document]]:
    """Loads a Markdown file: parents by file or section, chunks per section with a prefix.

    Args:
        path: Markdown file.
        tokenizer: Tokenizer of the embedding model.
        chunking: Split settings; `md_*`, `chunk_tokens` and `overlap_tokens` are used.

    Returns:
        The file's parents and chunks; both empty if the file has no content.
    """
    text = path.read_text(encoding="utf-8-sig").strip()
    sections = split_sections(text)
    if not sections:
        return [], []

    file_title = path.stem.replace("_", " ")
    level = chunking.md_parent_heading_level
    whole_file = count_tokens(text, tokenizer) <= chunking.md_whole_file_tokens
    if whole_file:
        groups = [sections]
    else:
        # `groupby` merges only adjacent sections, so a repeated heading does not join
        # parts from different places in the file.
        groups = [
            list(group) for _, group in groupby(sections, key=lambda s: parent_headings(s, level))
        ]

    parents: list[Parent] = []
    chunks: list[Document] = []
    for number, group in enumerate(groups, start=1):
        if whole_file:
            ref = Reference(path.name)
            markdown = text
        else:
            headings = parent_headings(group[0], level)
            ref = Reference(path.name, section=breadcrumb(headings, ""))
            title = breadcrumb(headings, file_title)
            markdown = "\n\n".join([title, *(section.text for section in group)])
        parent = Parent(ref, number, markdown)
        parents.append(parent)

        texts: list[str] = []
        for section in group:
            prefix = breadcrumb(section.headings, file_title)
            parts = split_tokens(
                section.text, tokenizer, chunking.chunk_tokens, chunking.overlap_tokens
            )
            texts += [f"{prefix}\n\n{part}" for part in parts]
        chunks += build_chunks(parent, texts)
    return parents, chunks
