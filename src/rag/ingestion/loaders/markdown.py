"""Markdown split by headings.

1. The parent is the whole file if it has at most `WHOLE_FILE_TOKENS` tokens. Otherwise it is
   a section down to `PARENT_HEADING_LEVEL` together with its subsections.
2. Each section is split separately and every chunk gets its heading path as a prefix.
   The prefix does not count towards the chunk's token limit.
"""

import re
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path

from langchain_core.documents import Document
from tokenizers import Tokenizer

from rag.models import Page, build_chunks
from rag.tokens import count_tokens, split_tokens

WHOLE_FILE_TOKENS = 1500
PARENT_HEADING_LEVEL = 3  # nagłówki głębsze niż `###` nie tworzą nowego rodzica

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


def parent_headings(section: Section) -> tuple[tuple[int, str], ...]:
    """Returns the section's headings down to `PARENT_HEADING_LEVEL`.

    Sections with equal results belong to the same parent.

    Args:
        section: A section.

    Returns:
        The truncated heading path.
    """
    return tuple(h for h in section.headings if h[0] <= PARENT_HEADING_LEVEL)


def load_markdown(path: Path, tokenizer: Tokenizer) -> tuple[list[Page], list[Document]]:
    """Loads a Markdown file: parents by file or section, chunks per section with a prefix.

    Args:
        path: Markdown file.
        tokenizer: Tokenizer of the embedding model.

    Returns:
        The file's parents and chunks; both empty if the file has no content.
    """
    text = path.read_text(encoding="utf-8-sig").strip()
    sections = split_sections(text)
    if not sections:
        return [], []

    file_title = path.stem.replace("_", " ")
    whole_file = count_tokens(text, tokenizer) <= WHOLE_FILE_TOKENS
    if whole_file:
        groups = [sections]
    else:
        # `groupby` łączy tylko sąsiednie sekcje, więc powtórzony nagłówek nie scali
        # fragmentów z różnych miejsc pliku.
        groups = [list(group) for _, group in groupby(sections, key=parent_headings)]

    pages: list[Page] = []
    chunks: list[Document] = []
    for number, group in enumerate(groups, start=1):
        if whole_file:
            title, markdown = file_title, text
        else:
            title = breadcrumb(parent_headings(group[0]), file_title)
            markdown = "\n\n".join([title, *(section.text for section in group)])
        page = Page(path.name, number, [], markdown, title)
        pages.append(page)

        texts: list[str] = []
        for section in group:
            prefix = breadcrumb(section.headings, file_title)
            texts += [f"{prefix}\n\n{part}" for part in split_tokens(section.text, tokenizer)]
        chunks += build_chunks(page, texts)
    return pages, chunks
