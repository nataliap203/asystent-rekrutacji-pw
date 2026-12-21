"""Agent tool `szukaj_w_dokumentach`: searches the admission documents with the retriever."""

from typing import Annotated

from langchain.tools import BaseTool, ToolRuntime, tool
from langchain_core.messages import ToolMessage
from langchain_core.retrievers import BaseRetriever
from langgraph.types import Command
from pydantic import Field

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
    def szukaj_w_dokumentach(
        zapytanie: Annotated[
            str,
            Field(
                description="Zapytanie po polsku, samodzielne i bez zaimków, np. „termin "
                "rejestracji w IRK”, a nie „kiedy to jest”."
            ),
        ],
        runtime: ToolRuntime[None, SourcesState],
    ) -> Command:
        """Wyszukuje fragmenty dokumentów rekrutacyjnych PW pasujące do zapytania.

        Dokumenty obejmują: studia stacjonarne i niestacjonarne I i II stopnia, doktoraty,
        kursy, studia podyplomowe, certyfikaty językowe, oświadczenia, kontakty i odesłania
        oraz zasady rekrutacji (terminy, wymagane dokumenty, procedury, przeliczanie wyników).
        Do pytań o próg punktowy użyj `sprawdz_prog`, a do liczenia punktów `oblicz_punkty`.

        Zwraca kilka najlepszych fragmentów ponumerowanych [n]; numery są stałe w całej
        rozmowie.

        Jak szukać: pytanie złożone rozbij na osobne zapytania, po jednej informacji. Nie
        powtarzaj zapytania, które dało wyniki, i nie szukaj tego samego innymi słowami. Po
        „Brak wyników” spróbuj najwyżej raz innego sformułowania, a potem odpowiedz, że
        w dokumentach nie ma tej informacji.
        """
        text, new = number_sources(runtime.state.get("documents", []), retriever.invoke(zapytanie))
        message = ToolMessage(
            text or "Brak wyników dla tego zapytania.", tool_call_id=runtime.tool_call_id
        )
        return Command(update={"documents": new, "messages": [message]})

    return szukaj_w_dokumentach
