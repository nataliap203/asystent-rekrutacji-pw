"""PDF: a page is the parent, chunks are whole paragraphs and table rows of that page.

1. MinerU parses the file and `build_render_plan` gives a list of `PlannedBlock` per page.
2. The blocks of each page are rendered to Markdown and joined into one text: the parent.
3. The same blocks give the units of the chunks: a line of text or a table row written as
   "column: value". Units are packed into chunks, so a row is never cut or left without its
   column names.
4. Every chunk is prefixed with the document title, so that pages of similar documents (e.g. first
   and second degree studies) can be told apart.

Note: the planner merges blocks spanning several pages (e.g. tables) into a block on the first
of them. Such a "page" then covers several PDF pages and the following ones may be empty.
"""

import logging
from pathlib import Path

from docvortex.options import LatexDelimitersConfig
from docvortex.render._internal.common.html_table import HtmlTableError
from docvortex.render._internal.common.planner import PlannedBlock, SourceNode, build_render_plan
from docvortex.render._internal.markdown.blocks import render_planned_block
from docvortex.render._internal.markdown.inline import render_inline_content
from docvortex.schema import (
    PAGE_AUXILIARY_BLOCK_TYPES,
    PageFootnoteBlock,
    TableAnnotationBlock,
    TableBlock,
    TableBodyBlock,
)
from langchain_core.documents import Document
from mineru.parser import parse
from mineru.render import RenderMode
from tokenizers import Tokenizer

from rag.config import Chunking
from rag.ingestion.chunking import build_chunks, pack_units
from rag.ingestion.tables import table_rows
from rag.models import Parent, Reference

logger = logging.getLogger(__name__)

DELIMITERS = LatexDelimitersConfig()


def source_page_numbers(node: SourceNode) -> set[int]:
    """Collects page numbers from a block's whole source tree, including merged blocks.

    Args:
        node: Root of the block's source map.

    Returns:
        Page numbers (from 1).
    """
    numbers = {ref.page_idx + 1 for ref in node.refs}
    for child in node.children:
        numbers |= source_page_numbers(child)
    return numbers


def block_units(block: PlannedBlock, markdown: str) -> list[str]:
    """Splits a block into the smallest texts that a chunk should not cut.

    Args:
        block: Planned block of a page.
        markdown: The block rendered to Markdown.

    Returns:
        Table: captions, rows (see `table_rows`) and footnotes. Other blocks, and tables that
        cannot be read: non-empty lines of `markdown`.
    """
    content = block.block
    text = markdown
    if isinstance(content, PageFootnoteBlock):  # the Markdown wraps it in styled HTML tags
        text = render_inline_content(content.content, DELIMITERS)
    elif isinstance(content, TableBlock):
        units: list[str] = []
        try:
            for child in content.content:
                if isinstance(child, TableBodyBlock):
                    units += table_rows(child.content)
                elif isinstance(child, TableAnnotationBlock):
                    units.append(render_inline_content(child.content, DELIMITERS))
        except HtmlTableError as err:
            logger.warning("Table on page %d indexed as plain text: %s", block.page_idx + 1, err)
        else:
            return [unit for unit in units if unit.strip()]
    return [line for line in text.splitlines() if line.strip()]


def render_page(
    source: str, number: int, blocks: list[PlannedBlock]
) -> tuple[Parent, list[str]] | None:
    """Renders the blocks of one page into a single Markdown parent.

    Removed blocks and page furniture (headers, footers, page numbers) are skipped.

    Args:
        source: File name of the PDF.
        number: Page number (from 1).
        blocks: Planned blocks of the page.

    Returns:
        The parent (its reference lists every source page) and the units of its chunks (see
        `block_units`), or None if the page has no content.
    """
    parts: list[str] = []
    units: list[str] = []
    source_pages = {number}
    for block in blocks:
        if block.removed or block.block.type in PAGE_AUXILIARY_BLOCK_TYPES:
            continue
        text = render_planned_block(block, delimiters=DELIMITERS, asset_base_url="")
        if not text or not text.strip():
            continue
        parts.append(text.strip("\n"))
        units += block_units(block, text)
        if block.sources is not None:
            source_pages |= source_page_numbers(block.sources)

    if not parts:
        return None
    ref = Reference(source, pages=tuple(sorted(source_pages)))
    return Parent(ref, number, "\n\n".join(parts)), units


def render_pages(pdf_path: Path) -> list[tuple[Parent, list[str]]]:
    """Parses a PDF with MinerU and renders its non-empty pages.

    Args:
        pdf_path: PDF file.

    Returns:
        Pages with content and the units of their chunks, in order.
    """
    result = parse(pdf_path, tier="standard")
    plan = build_render_plan(result.middle_json, include_source_map=True, mode=RenderMode.DEFAULT)
    pages = (
        render_page(pdf_path.name, number, blocks) for number, blocks in enumerate(plan, start=1)
    )
    return [page for page in pages if page is not None]


def load_pdf(
    path: Path, tokenizer: Tokenizer, chunking: Chunking
) -> tuple[list[Parent], list[Document]]:
    """Loads a PDF: one parent per page, chunks made of its whole paragraphs and table rows.

    Every chunk is prefixed with the document title; the prefix does not count towards the
    chunk's token limit.

    Args:
        path: PDF file.
        tokenizer: Tokenizer of the embedding model.
        chunking: Split settings; `pdf_chunk_tokens` is used.

    Returns:
        The file's parents and chunks.
    """
    pages = render_pages(path)
    title = path.stem.replace("_", " ")
    chunks = [
        chunk
        for parent, units in pages
        for chunk in build_chunks(
            parent,
            [
                f"{title}\n\n{text}"
                for text in pack_units(units, tokenizer, chunking.pdf_chunk_tokens)
            ],
        )
    ]
    return [parent for parent, _ in pages], chunks
