"""Admission-score calculator: pure rules, no LLM.

Implements the conversion of exam results to points P (0-100) from the PW admission rules,
items 1-10 ("Przeliczanie ocen maturalnych na punkty P"). Item 11 ("ustala Pełnomocnik") is out of
scope. Error messages are in Polish because the agent shows them to the user.
"""

import csv
import difflib
import math
import re
import unicodedata
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path
from typing import Literal

System = Literal[
    "matura",
    "matura_2005_2006",
    "dwujezyczna",
    "stara_matura",
    "ib",
    "eb",
    "wschodnia",
    "uk",
    "irlandia",
    "usa",
    "inne_zagraniczne",
]
"""Supported result systems (see `points`)."""

SYSTEMS: tuple[str, ...] = System.__args__
"""All values of `System`."""

FOREIGN_LANGUAGE_FULL = frozenset({"ib", "eb", "wschodnia", "inne_zagraniczne"})
"""Systems where the foreign language always gets Pjo = 100 (items 6, 7, 8 and 10)."""

BASIC_LEVEL_FACTOR = 0.5
"""Basic-level matura results count at half (item 1)."""

BILINGUAL_FACTOR = 1.25
"""Bilingual matura: 1.25 x the written part, at most 100 points (item 3)."""

_OLD_MATURA_6 = {
    "celujący": 100,
    "bardzo dobry": 85,
    "dobry": 70,
    "dostateczny": 50,
    "mierny": 30,
    "dopuszczający": 30,
}
_OLD_MATURA_4 = {"bardzo dobry": 100, "dobry": 70, "dostateczny": 30}
_NUMERIC_6 = {6: "celujący", 5: "bardzo dobry", 4: "dobry", 3: "dostateczny", 2: "mierny"}
_NUMERIC_4 = {5: "bardzo dobry", 4: "dobry", 3: "dostateczny"}

_UK = {"A*": 100, "A": 90, "B": 75, "C": 60, "D": 45, "E": 30}
_IRELAND = {1: 100, 2: 89, 3: 79, 4: 69, 5: 59, 6: 49, 7: 39, 8: 0}
_USA = {
    "A+": 100,
    "A": 100,
    "A-": 94,
    "B+": 87,
    "B": 80,
    "B-": 75,
    "C+": 67,
    "C": 60,
    "C-": 54,
    "D+": 46,
    "D": 40,
    "D-": 30,
}


def points(
    system: System,
    wynik: float | str | None = None,
    *,
    poziom: str | None = None,
    ustna: float | str | None = None,
    podstawowy: float | None = None,
    rozszerzony: float | None = None,
    skala: Literal[4, 6] = 6,
    maks: float | None = None,
    jezyk_obcy: bool = False,
) -> float:
    """Converts one exam result to points P (0-100) for the qualification formula.

    The parameters used depend on `system`:

    * `matura` (item 1; years 2002 and 2007-2026): `wynik` is a percentage, `poziom` is
      `"rozszerzony"` (default) or `"podstawowy"` (x0.5). With both levels on a 2007 certificate
      pass only the extended one.
    * `matura_2005_2006` (item 2): `podstawowy` and `rozszerzony` percentages; a missing extended
      result counts as 0. P = 0.4 * podstawowy + 0.6 * rozszerzony.
    * `dwujezyczna` (item 3, foreign language only): `wynik` is the written part in percent;
      P = min(100, 1.25 * wynik).
    * `stara_matura` (item 5, matura before 2005): `wynik` is the grade, `skala` is 6 or 4. The
      grade is a name ("celujący", "bardzo dobry", "dobry", "dostateczny", "mierny",
      "dopuszczający") or a number (6-2 on the 6-point scale, 5-3 on the 4-point one). With `ustna`
      (the oral part graded separately) P is the mean of the points of both grades.
    * `ib` (item 6): `wynik` is the grade 1-7, `poziom` is `"HL"` or `"SL"`;
      P = round(100/7 * wynik) for HL and round(60/7 * wynik) for SL.
    * `eb` (item 7): `wynik` is the grade 0-10 of the written exam; P = 10 * wynik.
    * `wschodnia` (item 8; Belarus, Lithuania, Ukraine, Russia): `wynik` is the central exam
      result (CT, Brandos Atestatas, ZNO, EGE), taken as is.
    * `uk` (item 9): `wynik` is the letter grade (A*, A, B, C, D, E), `poziom` is `"A"` (default)
      or `"AS"` (x0.5).
    * `irlandia` (item 9): `wynik` is `"H1"`-`"H8"` or `"O1"`-`"O7"`; O grades use the same table
      and count x0.5.
    * `usa` (item 9): `wynik` is the letter grade (A+ ... D-), `poziom` is `"rozszerzony"`
      (default; Honor/AP, x1) or `"podstawowy"` (x0.8).
    * `inne_zagraniczne` (item 10): P = 100 * `wynik` / `maks`.

    Only the written part of Polish and foreign language exams counts (item 4); the caller passes
    that part. For IB, EB, eastern and other foreign certificates the foreign language gets
    Pjo = 100 regardless of the result, so pass `jezyk_obcy=True` (then `wynik` may be omitted).
    The UK, Ireland and USA tables have no such rule: the language is converted like any subject.

    Args:
        system: Result system, one of `SYSTEMS`.
        wynik: Main result: percentage, grade or score (see above).
        poziom: Exam level (see above).
        ustna: Oral part grade for `stara_matura`.
        podstawowy: Basic-level percentage for `matura_2005_2006`.
        rozszerzony: Extended-level percentage for `matura_2005_2006`.
        skala: Grading scale of `stara_matura` (6 or 4).
        maks: Maximum possible score for `inne_zagraniczne`.
        jezyk_obcy: Whether the subject is the foreign language.

    Returns:
        Points P in the range 0-100.

    Raises:
        ValueError: On an unknown system, a missing or out-of-range result, or an unknown grade
            or level. The message is in Polish.
    """
    if system not in SYSTEMS:
        raise ValueError(f"Nieznany system '{system}'. Dostępne: {', '.join(SYSTEMS)}.")
    if jezyk_obcy and system in FOREIGN_LANGUAGE_FULL:
        return 100.0

    if system == "matura":
        value = _percent(wynik, "wynik")
        level = _choice(poziom or "rozszerzony", ("rozszerzony", "podstawowy"), "poziom")
        return value * BASIC_LEVEL_FACTOR if level == "podstawowy" else value
    if system == "matura_2005_2006":
        basic = _percent(podstawowy, "podstawowy")
        extended = 0.0 if rozszerzony is None else _percent(rozszerzony, "rozszerzony")
        return 0.4 * basic + 0.6 * extended
    if system == "dwujezyczna":
        return min(100.0, BILINGUAL_FACTOR * _percent(wynik, "wynik"))
    if system == "stara_matura":
        grades = [wynik] if ustna is None else [wynik, ustna]
        values = [_old_matura_points(grade, skala) for grade in grades]
        return sum(values) / len(values)
    if system == "ib":
        grade = _number(wynik, "wynik", 1, 7)
        level = _choice((poziom or "").upper(), ("HL", "SL"), "poziom")
        return float(_round_half_up((100 if level == "HL" else 60) / 7 * grade))
    if system == "eb":
        return 10 * _number(wynik, "wynik", 0, 10)
    if system == "wschodnia":
        return _percent(wynik, "wynik")
    if system == "uk":
        base = _lookup(_UK, _grade_text(wynik).upper(), "ocena", "A*, A, B, C, D, E")
        level = _choice((poziom or "A").upper(), ("A", "AS"), "poziom")
        return base * BASIC_LEVEL_FACTOR if level == "AS" else float(base)
    if system == "irlandia":
        return _ireland_points(wynik)
    if system == "usa":
        base = _lookup(_USA, _grade_text(wynik).upper(), "ocena", "A+, A, A-, B+ ... D-")
        level = _choice(poziom or "rozszerzony", ("rozszerzony", "podstawowy"), "poziom")
        return base * 0.8 if level == "podstawowy" else float(base)
    # inne_zagraniczne
    if maks is None or maks <= 0:
        raise ValueError("Dla 'inne_zagraniczne' podaj dodatni maksymalny wynik (maks).")
    return 100 * _number(wynik, "wynik", 0, maks) / maks


def technik_points(wyniki: Sequence[float]) -> float:
    """Converts the exam results of a technician diploma to points Pwyb (0-100).

    Pwyb is the arithmetic mean of all percentage results listed on the diploma, rounded up to an
    integer; a single result is taken as is (rules: "Przeliczanie ocen z dyplomu technika").

    Args:
        wyniki: Percentage results (0-100) of the exams on the diploma.

    Returns:
        Points Pwyb in the range 0-100.

    Raises:
        ValueError: If there are no results or one is outside 0-100. The message is in Polish.
    """
    if len(wyniki) == 0:
        raise ValueError("Podaj co najmniej jeden wynik z dyplomu technika.")
    values = [_percent(value, "wynik z dyplomu") for value in wyniki]
    if len(values) == 1:
        return values[0]
    # The rounding to 9 places keeps float noise (e.g. 70.00000000000001) from rounding up.
    return float(math.ceil(round(sum(values) / len(values), 9)))


def _round_half_up(value: float) -> int:
    """Rounds to the nearest integer, halves up (`round` would round half to even)."""
    return math.floor(value + 0.5)


def _number(value: float | str | None, name: str, low: float, high: float) -> float:
    """Validates a numeric argument against an inclusive range."""
    if value is None or isinstance(value, bool | str):
        raise ValueError(f"Podaj liczbowy wynik ({name}).")
    if not low <= value <= high:
        raise ValueError(f"Wartość {name}={value} poza zakresem {low}-{high}.")
    return float(value)


def _percent(value: float | str | None, name: str) -> float:
    """Validates a percentage result (0-100)."""
    return _number(value, name, 0, 100)


def _choice(value: str, allowed: tuple[str, ...], name: str) -> str:
    """Validates that `value` is one of the allowed options."""
    if value not in allowed:
        raise ValueError(f"Nieznana wartość {name}='{value}'. Dostępne: {', '.join(allowed)}.")
    return value


def _lookup(table: dict, key: str | int, name: str, available: str) -> int:
    """Looks a grade up in a conversion table."""
    if key not in table:
        raise ValueError(f"Nieznana {name} '{key}'. Dostępne: {available}.")
    return table[key]


def _grade_text(grade: float | str | None) -> str:
    """Normalizes a letter grade ('(B+)', ' b+ ') to a bare string."""
    if isinstance(grade, str):
        return grade.strip().strip("()").strip()
    raise ValueError("Podaj ocenę literową jako tekst, np. 'B+'.")


def _old_matura_points(grade: float | str | None, scale: int) -> float:
    """Converts a school-certificate grade of the old matura to points (item 5)."""
    if scale not in (4, 6):
        raise ValueError("Skala ocen musi być 4- albo 6-stopniowa (skala=4 lub 6).")
    table = _OLD_MATURA_6 if scale == 6 else _OLD_MATURA_4
    if isinstance(grade, int | float) and not isinstance(grade, bool):
        names = _NUMERIC_6 if scale == 6 else _NUMERIC_4
        name = names.get(int(grade)) if grade == int(grade) else None
    elif isinstance(grade, str):
        name = grade.strip().lower()
    else:
        name = None
    if name is None or name not in table:
        raise ValueError(
            f"Nieznana ocena '{grade}' w skali {scale}-stopniowej. Dostępne: {', '.join(table)}."
        )
    return float(table[name])


def _ireland_points(grade: float | str | None) -> float:
    """Converts an Irish Leaving Certificate grade (H1-H8, O1-O7; O counts x0.5)."""
    text = _grade_text(grade).upper()
    letter, digits = text[:1], text[1:]
    if letter not in ("H", "O") or not digits.isdigit():
        raise ValueError(f"Nieznana ocena '{text}'. Dostępne: H1-H8, O1-O7.")
    number = int(digits)
    if letter == "O" and number > 7:
        raise ValueError(f"Nieznana ocena '{text}'. Dostępne: H1-H8, O1-O7.")
    base = _lookup(_IRELAND, number, "ocena", "H1-H8, O1-O7")
    return base * BASIC_LEVEL_FACTOR if letter == "O" else float(base)


# --- Qualification points (PK) -------------------------------------------------------------

TOOLS_DIR = Path(__file__).resolve().parents[2] / "data" / "tools"
"""Directory with `wagi.csv` and `technik.csv` (checked against the admission PDFs)."""

CHOICE_SUBJECTS = ("FIZ", "CHEM", "INF", "BIOL", "GEO", "WOS", "JP", "HIS")
"""Subjects that can be the "przedmiot do wyboru" in `wagi.csv`."""

SUBJECTS = ("MAT", *CHOICE_SUBJECTS, "JO")
"""All subject codes accepted in the results."""

FORMS = ("stacjonarne", "niestacjonarne")
PLACES = ("Warszawa", "Płock")


class KwalifikacjaError(ValueError):
    """The score cannot be computed; the (Polish) message says what to fix.

    Attributes:
        opcje: Options to choose from (e.g. ambiguous majors as `"Budownictwo (stacjonarne,
            Warszawa)"` or close names), empty when there are none.
    """

    def __init__(self, message: str, opcje: Sequence[str] = ()):
        """Creates the error.

        Args:
            message: Polish explanation shown to the user.
            opcje: Options to choose from, if any.
        """
        super().__init__(message)
        self.opcje = tuple(opcje)


@dataclass(frozen=True)
class Zawod:
    """A technician profession accepted for a major, with its weight W."""

    nazwa: str
    symbol: str
    waga: float
    zrodlo: str


@dataclass(frozen=True)
class Kierunek:
    """A major (one row of `wagi.csv`) with its technician professions."""

    forma: str
    miejsce: str
    nazwa: str
    wagi: dict[str, float]
    zrodlo: str
    zawody: tuple[Zawod, ...] = ()

    @property
    def etykieta(self) -> str:
        """Human-readable name with form and place, e.g. `Budownictwo (stacjonarne, Płock)`."""
        return f"{self.nazwa} ({self.forma}, {self.miejsce})"


@dataclass(frozen=True)
class Skladnik:
    """One term of the PK formula: `punkty = p * w`."""

    nazwa: str
    p: float
    w: float
    punkty: float


@dataclass(frozen=True)
class Wynik:
    """Result of `kwalifikacja`.

    Attributes:
        pk: Qualification points.
        kierunek: The matched major.
        skladniki: The three terms: mathematics, the best choice (subject or technician
            diploma) and foreign language.
        wybrany: The chosen term: a subject code (e.g. `FIZ`) or `technik: <zawód>`.
        zrodlo: Source page ids: the weights page and, if a diploma was chosen, its page.
        pominiete: Given choice subjects that have no weight on this major.
    """

    pk: float
    kierunek: Kierunek
    skladniki: tuple[Skladnik, ...]
    wybrany: str
    zrodlo: tuple[str, ...]
    pominiete: tuple[str, ...] = ()


def load_data(directory: Path = TOOLS_DIR) -> tuple[Kierunek, ...]:
    """Reads `wagi.csv` and `technik.csv` into majors with their technician professions.

    A technician row is assigned to the major of the same form whose name matches after removing
    the parenthesis ("(PW Filia w Płocku)" means Płock, any other or none means Warszawa unless
    only Płock has that major).

    Args:
        directory: Directory with both files.

    Returns:
        All majors, in file order.

    Raises:
        ValueError: If a technician row matches no major (the data files disagree).
    """
    majors: dict[tuple[str, str, str], Kierunek] = {}
    with (directory / "wagi.csv").open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            wagi = {code: float(row[code]) for code in SUBJECTS if row[code]}
            major = Kierunek(
                forma=row["forma"],
                miejsce=row["miejsce"],
                nazwa=row["kierunek"],
                wagi=wagi,
                zrodlo=row["zrodlo"],
            )
            majors[(major.forma, major.miejsce, _norm(major.nazwa))] = major

    professions: dict[tuple[str, str, str], list[Zawod]] = {key: [] for key in majors}
    with (directory / "technik.csv").open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            key = _technik_major_key(row["forma"], row["kierunek"], majors)
            professions[key].append(
                Zawod(row["zawod"], row["symbol"], float(row["waga"]), row["zrodlo"])
            )
    return tuple(replace(major, zawody=tuple(professions[key])) for key, major in majors.items())


@cache
def default_data() -> tuple[Kierunek, ...]:
    """Loads the data from `TOOLS_DIR` once."""
    return load_data()


def find_major(
    nazwa: str,
    forma: str | None = None,
    miejsce: str | None = None,
    dane: Sequence[Kierunek] | None = None,
) -> Kierunek:
    """Finds exactly one major by name, form and place.

    The name (Polish or English, both are rows of `wagi.csv`) is compared case-, space- and
    diacritic-insensitively. It never guesses: several matches or none raise an error listing the
    options.

    Args:
        nazwa: Major name, Polish or English.
        forma: `"stacjonarne"` or `"niestacjonarne"`; omit to allow both.
        miejsce: `"Warszawa"` or `"Płock"`; omit to allow both.
        dane: Majors to search; default: the data in `TOOLS_DIR`.

    Returns:
        The only major that matches.

    Raises:
        KwalifikacjaError: If the form or place is unknown, the major is ambiguous (`opcje` lists
            the candidates) or not found (`opcje` lists similar names).
    """
    majors = default_data() if dane is None else dane
    forms = _normalize_filter(forma, FORMS, "formę")
    places = _normalize_filter(miejsce, PLACES, "miejsce")

    wanted = _norm(nazwa)
    named = [m for m in majors if _norm(m.nazwa) == wanted]
    matches = [
        m
        for m in named
        if (forms is None or m.forma == forms) and (places is None or m.miejsce == places)
    ]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise KwalifikacjaError(
            f"Kierunek '{nazwa}' jest niejednoznaczny. Podaj formę studiów i miejsce.",
            [m.etykieta for m in matches],
        )
    if named:
        raise KwalifikacjaError(
            f"Kierunek '{nazwa}' nie jest dostępny w podanej formie lub miejscu.",
            [m.etykieta for m in named],
        )
    labels = {_norm(m.nazwa): m.nazwa for m in majors}
    close = difflib.get_close_matches(wanted, list(labels), n=5, cutoff=0.6)
    similar = [labels[name] for name in close]
    hint = f" Podobne nazwy: {', '.join(similar)}." if similar else ""
    raise KwalifikacjaError(f"Nie znaleziono kierunku '{nazwa}'.{hint}", similar)


def kwalifikacja(
    kierunek: str,
    forma: str | None,
    miejsce: str | None,
    wyniki: Mapping[str, float],
    technik: tuple[str, float] | None = None,
    konkurs: Collection[str] = (),
    *,
    dane: Sequence[Kierunek] | None = None,
) -> Wynik:
    """Computes PK = Pmat*Wmat + Pwyb*W + Pjo*Wjo for one major.

    Pwyb*W is the best product over the choice subjects given in `wyniki` that have a weight on
    this major and over the technician diploma (rule: "uwzględnia się przedmiot, który da
    najwyższą wartość PK"). Ties go to the first subject in `CHOICE_SUBJECTS` order, then the
    diploma.

    Args:
        kierunek: Major name (see `find_major`).
        forma: `"stacjonarne"` or `"niestacjonarne"`; `None` if not given.
        miejsce: `"Warszawa"` or `"Płock"`; `None` if not given.
        wyniki: Points P (0-100, already converted with `points`) by subject code, e.g.
            `{"MAT": 80, "FIZ": 60, "JO": 70}`.
        technik: Optional `(profession name or 6-digit symbol, Pwyb)` of a technician diploma;
            Pwyb comes from `technik_points`.
        konkurs: Subject codes for which the candidate is a laureate/finalist of a qualifying
            competition: P = 100 for them regardless of `wyniki`.
        dane: Majors to use; default: the data in `TOOLS_DIR`.

    Returns:
        PK with the breakdown, the chosen term and the source pages.

    Raises:
        KwalifikacjaError: If the major is not found or ambiguous, a subject code or value is
            invalid, mathematics or the foreign language is missing, no given choice subject has
            a weight on the major, or the profession is not accepted on it.
    """
    major = find_major(kierunek, forma, miejsce, dane)
    given = _subject_points(wyniki, konkurs)
    for code, label in (("MAT", "matematyki"), ("JO", "języka obcego")):
        if code not in given:
            raise KwalifikacjaError(f"Brak wyniku z {label} ({code}), a jest on wymagany.")

    options = [
        Skladnik(code, given[code], major.wagi[code], given[code] * major.wagi[code])
        for code in CHOICE_SUBJECTS
        if code in given and code in major.wagi
    ]
    skipped = tuple(c for c in CHOICE_SUBJECTS if c in given and c not in major.wagi)
    sources = [major.zrodlo]
    diploma_source = None
    if technik is not None:
        profession = _find_profession(major, technik[0])
        pwyb = _percent(technik[1], "wynik z dyplomu technika")
        options.append(
            Skladnik(f"technik: {profession.nazwa}", pwyb, profession.waga, pwyb * profession.waga)
        )
        diploma_source = profession.zrodlo
    if not options:
        available = ", ".join(
            f"{c} ({major.wagi[c]:.2f})" for c in CHOICE_SUBJECTS if c in major.wagi
        )
        raise KwalifikacjaError(
            f"Brak przedmiotu do wyboru: na kierunku {major.etykieta} liczą się {available}. "
            "Podaj wynik z jednego z nich."
        )

    best = max(options, key=lambda option: option.punkty)
    if best.nazwa.startswith("technik:") and diploma_source:
        sources.append(diploma_source)
    mat = Skladnik("MAT", given["MAT"], major.wagi["MAT"], given["MAT"] * major.wagi["MAT"])
    jo = Skladnik("JO", given["JO"], major.wagi["JO"], given["JO"] * major.wagi["JO"])
    return Wynik(
        pk=round(mat.punkty + best.punkty + jo.punkty, 6),
        kierunek=major,
        skladniki=(mat, best, jo),
        wybrany=best.nazwa,
        zrodlo=tuple(sources),
        pominiete=skipped,
    )


def _norm(text: str) -> str:
    """Normalizes a name for comparison: case, diacritics, punctuation and spaces."""
    text = text.casefold().replace("ł", "l")
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def _normalize_filter(value: str | None, allowed: tuple[str, ...], what: str) -> str | None:
    """Maps a user-given form or place to its canonical spelling."""
    if value is None or not value.strip():
        return None
    for option in allowed:
        if _norm(option) == _norm(value):
            return option
    raise KwalifikacjaError(f"Nieznana {what} '{value}'. Dostępne: {', '.join(allowed)}.")


def _subject_points(wyniki: Mapping[str, float], konkurs: Collection[str]) -> dict[str, float]:
    """Validates results and applies competitions (P = 100)."""
    given: dict[str, float] = {}
    for code, value in wyniki.items():
        name = code.strip().upper()
        if name not in SUBJECTS:
            raise KwalifikacjaError(
                f"Nieznany przedmiot '{code}'. Dostępne: {', '.join(SUBJECTS)}."
            )
        given[name] = _percent(value, f"P z {name}")
    for code in konkurs:
        name = code.strip().upper()
        if name not in SUBJECTS:
            raise KwalifikacjaError(
                f"Nieznany przedmiot '{code}'. Dostępne: {', '.join(SUBJECTS)}."
            )
        given[name] = 100.0
    return given


def _find_profession(major: Kierunek, profession: str) -> Zawod:
    """Finds a technician profession of a major by name or symbol."""
    wanted = _norm(profession)
    for zawod in major.zawody:
        if wanted in (_norm(zawod.nazwa), zawod.symbol):
            return zawod
    names = [z.nazwa for z in major.zawody]
    if not names:
        raise KwalifikacjaError(f"Na kierunku {major.etykieta} nie liczy się dyplom technika.")
    raise KwalifikacjaError(
        f"Zawód '{profession}' nie jest uwzględniany na kierunku {major.etykieta}. "
        f"Dostępne zawody: {', '.join(names)}.",
        names,
    )


def _technik_major_key(
    forma: str, kierunek: str, majors: Mapping[tuple[str, str, str], Kierunek]
) -> tuple[str, str, str]:
    """Maps a `technik.csv` major name to the key of its `wagi.csv` row."""
    base = _norm(re.sub(r"\(.*?\)", "", kierunek))
    places = ["Płock"] if "płocku" in kierunek.casefold() else ["Warszawa", "Płock"]
    for place in places:
        if (forma, place, base) in majors:
            return (forma, place, base)
    raise ValueError(f"technik.csv: brak kierunku '{kierunek}' ({forma}) w wagi.csv")
