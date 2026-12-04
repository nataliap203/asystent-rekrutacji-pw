"""CSV with any columns.

1. Each row is a separate chunk in the form "header: value".
2. A parent is a block of consecutive whole rows with the table title and header,
   up to `Chunking.csv_parent_tokens` tokens.
"""

import csv
import io
from pathlib import Path

from langchain_core.documents import Document
from tokenizers import Tokenizer

from rag.config import Chunking
from rag.ingestion.chunking import build_chunks
from rag.models import Parent, Reference
from rag.tokens import count_tokens


def read_csv(path: Path) -> tuple[list[str], list[list[str]]]:
    """Reads a CSV file, detecting the delimiter (`,`, `;` or tab) and skipping a BOM.

    Cells are stripped of whitespace and blank rows are skipped.

    Args:
        path: CSV file; the first row is the header.

    Returns:
        The header and the data rows.

    Raises:
        ValueError: If the file has no header or a row has a different number of columns.
    """
    text = path.read_text(encoding="utf-8-sig")
    try:
        dialect: type[csv.Dialect] | csv.Dialect = csv.Sniffer().sniff(
            text[:2048], delimiters=",;\t"
        )
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text, newline=""), dialect)

    header = [h.strip() for h in next(reader, [])]
    if not any(header):
        raise ValueError(f"{path.name}: empty file or missing header")

    rows: list[list[str]] = []
    for row in reader:
        if not any(cell.strip() for cell in row):
            continue
        if len(row) != len(header):
            raise ValueError(
                f"{path.name}, line {reader.line_num}: {len(row)} columns instead of {len(header)}"
            )
        rows.append([cell.strip() for cell in row])
    return header, rows


def row_to_text(title: str, header: list[str], values: list[str]) -> str:
    """Turns a row into a self-contained sentence for embedding.

    Args:
        title: Table title.
        header: Column names; underscores become spaces.
        values: Row values; empty ones are skipped.

    Returns:
        Text like `"Title. Column: value. Column: value."`.
    """
    facts = ". ".join(
        f"{name.replace('_', ' ')}: {value}"
        for name, value in zip(header, values, strict=True)
        if value
    )
    return f"{title}. {facts}."


def to_csv_line(values: list[str]) -> str:
    """Formats values as one CSV line, quoting them where needed.

    Args:
        values: Cell values.

    Returns:
        The line without a line terminator.
    """
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="").writerow(values)  # adds quotes where needed
    return buffer.getvalue()


def load_table(
    path: Path, tokenizer: Tokenizer, chunking: Chunking
) -> tuple[list[Parent], list[Document]]:
    """Loads a CSV: one chunk per row, parents made of row blocks up to `csv_parent_tokens`.

    A row is never split, so a row that alone exceeds the limit gets its own parent.

    Args:
        path: CSV file.
        tokenizer: Tokenizer of the embedding model.
        chunking: Split settings; `csv_parent_tokens` is used.

    Returns:
        The file's parents and chunks.

    Raises:
        ValueError: If the CSV is malformed (see `read_csv`).
    """
    header, rows = read_csv(path)
    title = path.stem.replace("_", " ")
    table_header = f"{title}\n\n{to_csv_line(header)}"

    groups: list[list[list[str]]] = []
    markdowns: list[str] = []
    first_rows: list[int] = []  # data row number (from 1) where each group starts
    for row_number, values in enumerate(rows, start=1):
        line = to_csv_line(values)
        if groups:
            candidate = f"{markdowns[-1]}\n{line}"
            if count_tokens(candidate, tokenizer) <= chunking.csv_parent_tokens:
                groups[-1].append(values)
                markdowns[-1] = candidate
                continue
        groups.append([values])
        markdowns.append(f"{table_header}\n{line}")
        first_rows.append(row_number)

    parents: list[Parent] = []
    chunks: list[Document] = []
    blocks = zip(groups, markdowns, first_rows, strict=True)
    for number, (group, markdown, first) in enumerate(blocks, start=1):
        ref = Reference(path.name, rows=(first, first + len(group) - 1))
        parent = Parent(ref, number, markdown)
        parents.append(parent)
        chunks += build_chunks(parent, [row_to_text(title, header, values) for values in group])
    return parents, chunks
