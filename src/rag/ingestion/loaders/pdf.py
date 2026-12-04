"""PDF: a page is the parent, chunks are token windows that never cross its boundary.

1. MinerU parses the file and `build_render_plan` gives a list of `PlannedBlock` per page.
2. The blocks of each page are rendered to Markdown and joined into one text.

Note: the planner merges blocks spanning several pages (e.g. tables) into a block on the first
of them. Such a "page" then covers several PDF pages and the following ones may be empty.
"""

from pathlib import Path

from docvortex.options import LatexDelimitersConfig
from docvortex.render._internal.common.planner import PlannedBlock, SourceNode, build_render_plan
from docvortex.render._internal.markdown.blocks import render_planned_block
from docvortex.schema import PAGE_AUXILIARY_BLOCK_TYPES
from langchain_core.documents import Document
from mineru.parser import parse
from mineru.render import RenderMode
from tokenizers import Tokenizer

from rag.config import Chunking
from rag.ingestion.chunking import build_chunks
from rag.models import Parent, Reference
from rag.tokens import split_tokens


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


def render_page(source: str, number: int, blocks: list[PlannedBlock]) -> Parent | None:
    """Renders the blocks of one page into a single Markdown parent.

    Removed blocks and page furniture (headers, footers, page numbers) are skipped.

    Args:
        source: File name of the PDF.
        number: Page number (from 1).
        blocks: Planned blocks of the page.

    Returns:
        The parent (its reference lists every source page), or None if it has no content.
    """
    parts: list[str] = []
    source_pages = {number}
    for block in blocks:
        if block.removed or block.block.type in PAGE_AUXILIARY_BLOCK_TYPES:
            continue
        text = render_planned_block(block, delimiters=LatexDelimitersConfig(), asset_base_url="")
        if not text or not text.strip():
            continue
        parts.append(text.strip("\n"))
        if block.sources is not None:
            source_pages |= source_page_numbers(block.sources)

    if not parts:
        return None
    ref = Reference(source, pages=tuple(sorted(source_pages)))
    return Parent(ref, number, "\n\n".join(parts))


def render_pages(pdf_path: Path) -> list[Parent]:
    """Parses a PDF with MinerU and renders its non-empty pages.

    Args:
        pdf_path: PDF file.

    Returns:
        Pages with content, in order.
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
    """Loads a PDF: one parent per page, token-window chunks within each page.

    Args:
        path: PDF file.
        tokenizer: Tokenizer of the embedding model.
        chunking: Split settings; `chunk_tokens` and `overlap_tokens` are used.

    Returns:
        The file's parents and chunks.
    """
    parents = render_pages(path)
    size, overlap = chunking.chunk_tokens, chunking.overlap_tokens
    chunks = [
        chunk
        for parent in parents
        for chunk in build_chunks(parent, split_tokens(parent.markdown, tokenizer, size, overlap))
    ]
    return parents, chunks
