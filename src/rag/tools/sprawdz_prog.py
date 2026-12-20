"""Agent tool `sprawdz_prog`: last year's point thresholds of a major, read from the CSV file.

The rows come from `Progi_punktowe_PW_2025_2026.csv` (the same file that is ingested), so the
model quotes the number instead of finding it in a search result. The CSV block (parent) that
contains each row is added to the thread's sources, so the answer can cite it as `[n]`.
"""

import difflib
from pathlib import Path

from langchain.tools import BaseTool, ToolRuntime, tool
from langgraph.types import Command
from pydantic import BaseModel, Field
from qdrant_client import QdrantClient

from rag.calculator import TOOLS_DIR, normalize_name
from rag.ingestion.loaders.table import read_csv
from rag.models import Reference
from rag.store import fetch_source_parents
from rag.tools.sources import SourcesState, number_sources, reply

THRESHOLDS_FILE = "Progi_punktowe_PW_2025_2026.csv"
"""Name of the file with the thresholds; it is also the `source` of its parents."""

THRESHOLDS_PATH = TOOLS_DIR.parent / "raw" / THRESHOLDS_FILE
"""Default location of the thresholds file (`DATA_DIR`)."""


class SprawdzProgArgs(BaseModel):
    """Arguments of the `sprawdz_prog` tool."""

    kierunek: str = Field(description="Nazwa kierunku po polsku albo angielsku.")


def read_thresholds(path: Path = THRESHOLDS_PATH) -> list[tuple[int, str, str, str]]:
    """Reads the thresholds file.

    Args:
        path: CSV file with the columns faculty, major, threshold.

    Returns:
        Rows as `(number, faculty, major, threshold)`; `number` counts data rows from 1, as in
        `Reference.rows`.
    """
    _, rows = read_csv(path)
    return [(n, row[0], row[1], row[2]) for n, row in enumerate(rows, start=1)]


def find_rows(
    kierunek: str, rows: list[tuple[int, str, str, str]]
) -> tuple[list[tuple[int, str, str, str]], list[str]]:
    """Finds the rows of a major.

    The name is normalized like in `calculator.find_major` (case, spaces, diacritics,
    punctuation) and matches a row when it equals the major name or is its beginning made of
    whole words: `Budownictwo` also finds `Budownictwo (jednolite studia magisterskie)`, but
    `Budow` finds nothing. A major offered by several faculties gives several rows.

    Args:
        kierunek: Major name.
        rows: Result of `read_thresholds`.

    Returns:
        The matching rows and, when there are none, similar major names (up to 5).
    """
    wanted = normalize_name(kierunek)
    matches = [
        row
        for row in rows
        if (name := normalize_name(row[2])) == wanted or name.startswith(f"{wanted} ")
    ]
    if matches:
        return matches, []
    names = {normalize_name(row[2]): row[2] for row in rows}
    close = difflib.get_close_matches(wanted, list(names), n=5, cutoff=0.6)
    return [], [names[name] for name in close]


def build_threshold_tool(
    client: QdrantClient, parents_collection: str, path: Path = THRESHOLDS_PATH
) -> BaseTool:
    """Creates the `sprawdz_prog` tool.

    Args:
        client: Qdrant client, used to fetch the CSV blocks with the rows as parents.
        parents_collection: Name of the parents collection.
        path: The thresholds file; its name must be the `source` of the ingested parents.

    Returns:
        A LangChain tool that updates `SourcesState.documents` with the blocks of the rows and
        answers with the thresholds and those numbered sources.
    """
    rows = read_thresholds(path)

    @tool("sprawdz_prog", args_schema=SprawdzProgArgs)
    def sprawdz_prog(runtime: ToolRuntime[None, SourcesState], **kwargs) -> Command:
        """Zwraca progi punktowe z rekrutacji 2025/2026 dla kierunku (wydział i próg w PK).

        Używaj do pytań o próg, o to, ile punktów trzeba mieć albo czy wynik kandydata
        wystarczył w poprzedniej rekrutacji. Próg dotyczy POPRZEDNIEJ rekrutacji (2025/2026),
        nie obecnej: zawsze to zaznacz w odpowiedzi.

        Zwraca wszystkie kierunki zaczynające się od podanej nazwy (np. „Budownictwo” także
        „Budownictwo (jednolite studia magisterskie)”). Kierunek oferowany na kilku wydziałach
        daje kilka wierszy: wybierz te, o które pyta kandydat, albo zapytaj, o który chodzi.
        Gdy nazwa nie pasuje, zwraca podobne nazwy.

        Aby sprawdzić, czy kandydat się łapie, najpierw policz jego PK w `oblicz_punkty`,
        a potem porównaj z progiem.
        """
        args = SprawdzProgArgs(**kwargs)
        found, similar = find_rows(args.kierunek, rows)
        if not found:
            hint = f" Podobne nazwy: {', '.join(similar)}." if similar else ""
            return reply(
                runtime, f"Błąd: nie znaleziono progu dla kierunku '{args.kierunek}'.{hint}"
            )

        numbers = {row[0] for row in found}
        parents = [
            doc
            for doc in fetch_source_parents(client, parents_collection, path.name)
            if (rows_ref := Reference.from_dict(doc.metadata["reference"]).rows)
            and any(rows_ref[0] <= n <= rows_ref[1] for n in numbers)
        ]
        parents.sort(key=lambda doc: doc.metadata["reference"]["rows"][0])
        sources, new = number_sources(runtime.state.get("documents", []), parents, with_text=False)

        lines = [
            "Progi punktowe z rekrutacji 2025/2026 (ostateczny próg punktowy):",
            *(f"- {faculty}, {major}: {threshold} pkt" for _, faculty, major, threshold in found),
        ]
        text = "\n".join(lines)
        if sources:
            text += f"\n\nŹródła (cytuj numery [n]):\n\n{sources}"
        return reply(runtime, text, new)

    return sprawdz_prog
