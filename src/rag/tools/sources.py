"""Sources shared by the agent's tools: the state with the thread's documents and their numbering.

Every tool that shows documents to the model registers them with `number_sources`, so `[n]` is
unique within a conversation thread and the answer can cite any of them.
"""

import operator
from collections.abc import Sequence
from typing import Annotated

from langchain.agents import AgentState
from langchain_core.documents import Document

from rag.generation import format_source


class SourcesState(AgentState):
    """Agent state: the messages plus the sources numbered across the whole thread.

    Attributes:
        documents: Parents shown to the model so far; `[n]` is `documents[n - 1]`. Tools
            return only the new ones, the reducer appends them.
    """

    documents: Annotated[list[Document], operator.add]


def number_sources(
    known: Sequence[Document], found: Sequence[Document]
) -> tuple[str, list[Document]]:
    r"""Numbers documents a tool found, continuing the numbering of the thread.

    A document the model has already seen keeps its number and is not added again.

    Args:
        known: Documents already in the state; `[n]` is `known[n - 1]`.
        found: Documents the tool found, best match first.

    Returns:
        The text for the model (`[n] (label)\\ntext` blocks) and the new documents only,
        which the tool puts in `Command.update["documents"]`.
    """
    numbers = {doc.id: n for n, doc in enumerate(known, start=1) if doc.id}
    new: list[Document] = []
    blocks: list[str] = []
    for doc in found:
        number = numbers.get(doc.id) if doc.id else None
        if number is None:
            new.append(doc)
            number = len(known) + len(new)
            if doc.id:
                numbers[doc.id] = number
        blocks.append(format_source(number, doc))
    return "\n\n".join(blocks), new
