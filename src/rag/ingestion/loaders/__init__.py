"""Format loaders; each returns the parents and chunks of one file.

To add a format, write a module with a `(path, tokenizer, chunking) -> (parents, chunks)` function and
register it in `LOADERS`.
"""

from pathlib import Path

from langchain_core.documents import Document
from tokenizers import Tokenizer

from rag.config import Chunking
from rag.ingestion.loaders.markdown import load_markdown
from rag.ingestion.loaders.pdf import load_pdf
from rag.ingestion.loaders.table import load_table
from rag.models import Parent

LOADERS = {".pdf": load_pdf, ".md": load_markdown, ".csv": load_table}


def load_document(
    path: Path, tokenizer: Tokenizer, chunking: Chunking
) -> tuple[list[Parent], list[Document]]:
    """Loads a file with the loader matching its extension.

    Args:
        path: File to load; its extension must be a key of `LOADERS`.
        tokenizer: Tokenizer of the embedding model.
        chunking: Split settings.

    Returns:
        The file's parents and chunks.

    Raises:
        KeyError: If the extension is not supported.
    """
    return LOADERS[path.suffix.lower()](path, tokenizer, chunking)
