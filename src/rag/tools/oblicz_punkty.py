"""Agent tool `oblicz_punkty`: admission score (PK) from exam results, computed by code, not by the LLM.

The tool converts every result to points P with `rag.calculator.points`, then computes PK with
`rag.calculator.kwalifikacja`. The pages the answer rests on (the rules from `zasady.csv` and the
weights page of the major) are added to the thread's sources, so the model can cite them as `[n]`.
"""

import csv
from typing import Literal

from langchain.tools import BaseTool, ToolRuntime, tool
from langgraph.types import Command
from pydantic import BaseModel, Field
from qdrant_client import QdrantClient

from rag import calculator
from rag.calculator import KwalifikacjaError, Wynik
from rag.store import fetch_parents_by_ids
from rag.tools.sources import SourcesState, number_sources, reply

RULES_FILE = calculator.TOOLS_DIR / "zasady.csv"
"""Pages of the admission rules by form and system (`forma, system, opis, zrodlo`)."""


Kod = Literal["MAT", "FIZ", "CHEM", "INF", "BIOL", "GEO", "WOS", "JP", "HIS", "JO"]
"""Subject codes; the same as `calculator.SUBJECTS`."""


class Przedmiot(BaseModel):
    """One exam result of the candidate."""

    kod: Kod = Field(
        description=(
            "Przedmiot: MAT matematyka, FIZ fizyka, CHEM chemia, INF informatyka, BIOL biologia, "
            "GEO geografia, WOS wiedza o społeczeństwie, JP język polski, HIS historia, "
            "JO język obcy nowożytny."
        )
    )
    wynik: float | str | None = Field(
        None,
        description=(
            "Wynik: procent (matura, 'wschodnia'), ocena (IB 1-7, EB 0-10, stara matura, "
            "np. 'dobry' albo 5), ocena literowa (UK, Irlandia, USA, np. 'B+', 'H2') albo "
            "liczba punktów ('inne_zagraniczne'). Pomiń dla JO w systemach ib, eb, wschodnia "
            "i inne_zagraniczne oraz gdy podano konkurs."
        ),
    )
    poziom: str | None = Field(
        None,
        description=(
            "matura i usa: 'rozszerzony' (domyślnie) albo 'podstawowy'; ib: 'HL' albo 'SL'; "
            "uk: 'A' (domyślnie) albo 'AS'. Poziom ustawiaj osobno dla każdego przedmiotu "
            "i tylko wtedy, gdy kandydat wprost podał go dla tego przedmiotu; w przeciwnym "
            "razie pomiń to pole (nie przenoś poziomu z jednego przedmiotu na inne)."
        ),
    )
    ustna: float | str | None = Field(
        None, description="stara_matura: ocena z części ustnej, jeśli wystawiona osobno."
    )
    podstawowy: float | None = Field(
        None, description="matura_2005_2006: wynik z poziomu podstawowego w procentach."
    )
    rozszerzony: float | None = Field(
        None, description="matura_2005_2006: wynik z poziomu rozszerzonego w procentach."
    )
    skala: Literal[4, 6] = Field(6, description="stara_matura: skala ocen, 4 albo 6.")
    maks: float | None = Field(
        None, description="inne_zagraniczne: maksymalna liczba punktów w tym systemie."
    )


class Dyplom(BaseModel):
    """Technician diploma."""

    zawod: str = Field(description="Nazwa zawodu (np. 'Technik elektronik') albo 6-cyfrowy symbol.")
    wyniki: list[float] = Field(
        description="Wyniki procentowe wszystkich egzaminów z dyplomu technika (0-100)."
    )


class ObliczPunktyArgs(BaseModel):
    """Arguments of the `oblicz_punkty` tool."""

    kierunek: str = Field(description="Nazwa kierunku po polsku albo angielsku.")
    system: calculator.System = Field(
        description=(
            "System wyników, taki sam dla wszystkich przedmiotów: matura (polska matura od "
            "2007 i 2002), matura_2005_2006, dwujezyczna (język obcy z matury dwujęzycznej, "
            "pozostałe przedmioty liczone jak matura), stara_matura (przed 2005), ib, eb, "
            "wschodnia (Białoruś, Litwa, Ukraina, Rosja), uk, irlandia, usa, inne_zagraniczne."
        )
    )
    przedmioty: list[Przedmiot] = Field(
        description="Wyniki kandydata. Wymagane: MAT i JO oraz co najmniej jeden przedmiot "
        "do wyboru (albo dyplom technika)."
    )
    forma: Literal["stacjonarne", "niestacjonarne"] | None = Field(
        None, description="Forma studiów; pomiń, jeśli kandydat jej nie podał."
    )
    miejsce: Literal["Warszawa", "Płock"] | None = Field(
        None, description="Miejsce studiów; pomiń, jeśli kandydat go nie podał."
    )
    technik: Dyplom | None = Field(None, description="Dyplom technika, jeśli kandydat go ma.")
    konkurs: list[Kod] = Field(
        default_factory=list,
        description="Kody przedmiotów, z których kandydat jest laureatem lub finalistą "
        "uprawniającego konkursu (P = 100).",
    )


def rules_pages(forma: str, system: str) -> list[str]:
    """Reads the pages of the rules that explain a conversion.

    Args:
        forma: `"stacjonarne"` or `"niestacjonarne"`.
        system: Result system or `"technik"`.

    Returns:
        Page ids (`file.pdf#p17`): the PK formula and the rules of `system`, without repeats.
    """
    pages: list[str] = []
    with RULES_FILE.open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            wanted = row["system"] in ("wzor", system)
            if row["forma"] == forma and wanted and row["zrodlo"] not in pages:
                pages.append(row["zrodlo"])
    return pages


def convert(system: str, przedmiot: Przedmiot) -> float:
    """Converts one result to points P.

    Args:
        system: Result system of the whole certificate.
        przedmiot: The result.

    Returns:
        Points P (0-100).

    Raises:
        ValueError: If the result is invalid for the system (message in Polish).
    """
    foreign = przedmiot.kod == "JO"
    if system == "dwujezyczna" and not foreign:
        system = "matura"  # the bilingual rule covers the foreign language only
    return calculator.points(
        system,  # ty: ignore[invalid-argument-type]
        przedmiot.wynik,
        poziom=przedmiot.poziom,
        ustna=przedmiot.ustna,
        podstawowy=przedmiot.podstawowy,
        rozszerzony=przedmiot.rozszerzony,
        skala=przedmiot.skala,
        maks=przedmiot.maks,
        jezyk_obcy=foreign,
    )


def compute(args: ObliczPunktyArgs) -> Wynik:
    """Converts the results and computes PK.

    A subject in `args.konkurs` without a result is dropped from the conversion: P = 100.

    Args:
        args: Tool arguments.

    Returns:
        PK with the breakdown.

    Raises:
        ValueError: On invalid results; `KwalifikacjaError` when PK cannot be computed.
    """
    wyniki: dict[str, float] = {}
    for przedmiot in args.przedmioty:
        if przedmiot.kod in args.konkurs and przedmiot.wynik is None:
            continue  # P = 100 comes from the competition
        wyniki[przedmiot.kod] = convert(args.system, przedmiot)
    technik = None
    if args.technik is not None:
        technik = (args.technik.zawod, calculator.technik_points(args.technik.wyniki))
    return calculator.kwalifikacja(
        args.kierunek, args.forma, args.miejsce, wyniki, technik, args.konkurs
    )


def describe(result: Wynik) -> str:
    """Formats the PK breakdown for the model.

    Args:
        result: Result of `kwalifikacja`.

    Returns:
        Polish text with PK, the formula terms and notes.
    """
    lines = [f"PK = {result.pk:g} pkt, kierunek {result.kierunek.etykieta}.", "Rozpisanie:"]
    for term in result.skladniki:
        lines.append(f"- {term.nazwa}: P={term.p:g} × W={term.w:g} = {term.punkty:g}")
    lines.append(f"Jako przedmiot do wyboru liczy się: {result.wybrany}.")
    if result.pominiete:
        lines.append(f"Bez wagi na tym kierunku (pominięte): {', '.join(result.pominiete)}.")
    return "\n".join(lines)


def build_points_tool(client: QdrantClient, parents_collection: str) -> BaseTool:
    """Creates the `oblicz_punkty` tool.

    Args:
        client: Qdrant client, used to fetch the source pages as parents.
        parents_collection: Name of the parents collection.

    Returns:
        A LangChain tool that updates `SourcesState.documents` with the pages of the rules and of
        the weights, and answers with the PK breakdown and those numbered sources.
    """

    @tool("oblicz_punkty", args_schema=ObliczPunktyArgs)
    def oblicz_punkty(runtime: ToolRuntime[None, SourcesState], **kwargs) -> Command:
        """Oblicza punkty kwalifikacyjne (PK) kandydata na wybrany kierunek PW.

        Zawsze używaj tego narzędzia do liczenia punktów; nigdy nie licz ich samodzielnie.
        Narzędzie samo przelicza wyniki na punkty P, wybiera najkorzystniejszy przedmiot
        (albo dyplom technika) i zwraca rozpisanie PK wraz ze źródłami [n].

        Wywołuj dopiero, gdy kandydat podał kierunek, wyniki z matematyki i języka obcego oraz
        z przedmiotu do wyboru (albo dyplom technika). Brakujących wyników nie zgaduj ani nie
        zakładaj: zapytaj kandydata. Forma i miejsce studiów są opcjonalne; pomiń je, jeśli
        kandydat ich nie podał. Gdy narzędzie zwróci błąd albo listę opcji (np. kilka
        pasujących kierunków), przekaż je kandydatowi i dopytaj.

        Poziom (`poziom`) ustawiaj tylko przy przedmiocie, dla którego kandydat go podał.
        Przykład: „matematyka 55%, chemia 42%, angielski podstawowy 91%” to MAT wynik 55
        (bez poziomu), CHEM wynik 42 (bez poziomu), JO wynik 91 poziom „podstawowy”.

        PK podawaj dokładnie tak, jak je zwróciło narzędzie, razem ze źródłami [n].
        """
        args = ObliczPunktyArgs(**kwargs)
        try:
            result = compute(args)
        except KwalifikacjaError as err:
            options = f" Opcje: {'; '.join(err.opcje)}." if err.opcje else ""
            return reply(runtime, f"Błąd: {err}{options}")
        except ValueError as err:
            return reply(runtime, f"Błąd: {err}")

        forma = result.kierunek.forma
        page_ids = [*rules_pages(forma, args.system), *result.zrodlo]
        if args.technik is not None:  # the diploma rules apply even if it did not win
            page_ids = [*rules_pages(forma, "technik"), *page_ids]
        found = fetch_parents_by_ids(client, parents_collection, list(dict.fromkeys(page_ids)))
        sources, new = number_sources(runtime.state.get("documents", []), found, with_text=False)
        text = describe(result)
        if sources:
            text += f"\n\nŹródła reguł i wag (cytuj numery [n]):\n\n{sources}"
        return reply(runtime, text, new)

    return oblicz_punkty
