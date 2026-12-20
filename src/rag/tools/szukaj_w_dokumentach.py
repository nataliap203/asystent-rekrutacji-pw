"""Agent tool `szukaj_w_dokumentach`: searches the admission documents with the retriever."""

from langchain.tools import BaseTool, ToolRuntime, tool
from langchain_core.messages import ToolMessage
from langchain_core.retrievers import BaseRetriever
from langgraph.types import Command

from rag.tools.sources import SourcesState, number_sources


def build_search_tool(retriever: BaseRetriever) -> BaseTool:
    """Creates the `szukaj_w_dokumentach` tool.

    Args:
        retriever: Retriever returning parents with `reference` in metadata; the number of
            results per call is its `k`.

    Returns:
        A LangChain tool that updates `SourcesState.documents` and answers with numbered sources.
    """

    @tool("szukaj_w_dokumentach")
    def szukaj_w_dokumentach(zapytanie: str, runtime: ToolRuntime[None, SourcesState]) -> Command:  # noqa: D417
        """Wyszukuje fragmenty dokumentów rekrutacyjnych PW pasujące do zapytania.

        Zwraca ponumerowane fragmenty [n]. Numery są stałe w całej rozmowie. Zapytanie
        formułuj samodzielnie i zrozumiale, bez zaimków (np. „termin rejestracji w IRK”,
        a nie „kiedy to jest”). Dla pytań złożonych szukaj osobno każdej informacji.

        Args:
            zapytanie: Zapytanie wyszukiwawcze po polsku.
        """
        text, new = number_sources(runtime.state.get("documents", []), retriever.invoke(zapytanie))
        message = ToolMessage(
            text or "Brak wyników dla tego zapytania.", tool_call_id=runtime.tool_call_id
        )
        return Command(update={"documents": new, "messages": [message]})

    return szukaj_w_dokumentach
