"""Sources shared by the agent's tools: the state with the thread's documents and their numbering.

Every tool that shows documents to the model registers them with `number_sources`, so `[n]` is
unique within a conversation thread and the answer can cite any of them.
"""

import operator
from collections.abc import Sequence
from typing import Annotated

from langchain.agents import AgentState
from langchain.tools import ToolRuntime
from langchain_core.documents import Document
from langchain_core.messages import ToolMessage
from langgraph.types import Command

from rag.generation import format_source
from rag.models import Reference


class SourcesState(AgentState):
    """Agent state: the messages plus the sources numbered across the whole thread.

    Attributes:
        documents: Parents shown to the model so far; `[n]` is `documents[n - 1]`. Tools
            return only the new ones, the reducer appends them.
    """

    documents: Annotated[list[Document], operator.add]


def reply(
    runtime: ToolRuntime[None, SourcesState], text: str, documents: list[Document] | None = None
) -> Command:
    """Wraps a tool's answer and its new sources in a state update.

    Args:
        runtime: The tool's runtime; supplies the id of the tool call.
        text: Answer for the model.
        documents: Sources new to the thread (from `number_sources`).

    Returns:
        The `Command` a tool returns.
    """
    message = ToolMessage(text, tool_call_id=runtime.tool_call_id)
    return Command(update={"documents": documents or [], "messages": [message]})


def number_sources(
    known: Sequence[Document], found: Sequence[Document], with_text: bool = True
) -> tuple[str, list[Document]]:
    r"""Numbers documents a tool found, continuing the numbering of the thread.

    A document the model has already seen keeps its number and is not added again.

    Args:
        known: Documents already in the state; `[n]` is `known[n - 1]`.
        found: Documents the tool found, best match first.
        with_text: Include the document text for the model (search results). Tools that
            compute an answer set it to False: the model gets only `[n] (label)` to cite, the
            text stays in the state and out of the model's context.

    Returns:
        The text for the model (`[n] (label)\\ntext` blocks, or `[n] (label)` lines) and the new
        documents only, which the tool puts in `Command.update["documents"]`.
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
        if with_text:
            blocks.append(format_source(number, doc))
        else:
            label = Reference.from_dict(doc.metadata["reference"]).label
            blocks.append(f"[{number}] ({label})")
    return ("\n\n" if with_text else "\n").join(blocks), new
