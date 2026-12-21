"""Ręczna ocena odpowiedzi z `make eval ARGS=--generate` (reguły: docs/ocena_reczna.md).

1. Eksport wyników do CSV z pustymi kolumnami `ocena` i `komentarz`:

       uv run python scripts/manual_review.py export eval/results/<plik>.json

   Tworzy `<plik>_ocena.csv` obok wyników. Istniejącego pliku nie nadpisuje bez --force,
   żeby nie skasować ocen. Oczekiwane odpowiedzi bierze z golden setu użytego w przebiegu.

2. Podsumowanie wypełnionego CSV:

       uv run python scripts/manual_review.py summary eval/results/<plik>_ocena.csv

   Wypisuje tabele w Markdownie i zapisuje je obok CSV (`<plik>_ocena.md`).

Oceny: poprawna, zbedna_odmowa, bledna (expected = answer);
poprawna_odmowa, bledna (expected = refuse / redirect).
Wielkość liter, polskie znaki i spacje nie mają znaczenia („Błędna” = bledna).
"""

import argparse
import csv
import io
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from rag.eval import GoldItem, load_golden

LABELS = ("poprawna", "poprawna_odmowa", "zbedna_odmowa", "bledna")
# Labels that make sense for each `expected` (docs/ocena_reczna.md) and those counted as success.
ALLOWED = {
    "answer": {"poprawna", "zbedna_odmowa", "bledna"},
    "refuse": {"poprawna_odmowa", "bledna"},
    "redirect": {"poprawna_odmowa", "bledna"},
}
SUCCESS = {"answer": {"poprawna"}, "refuse": {"poprawna_odmowa"}, "redirect": {"poprawna_odmowa"}}
# Labels typed by hand: "Błędna" -> "bledna", "zbędna odmowa" -> "zbedna_odmowa".
_PLAIN = str.maketrans("ąćęłńóśźż ", "acelnoszz_")


def fmt(value: Any) -> str:
    """Formats a metric value for the CSV.

    Args:
        value: Bool, number or None.

    Returns:
        `1`/`0` for bools, two decimals for floats, an empty string for None.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float):
        return f"{value:.2f}"
    return str(value)


def export_rows(results: dict[str, Any], golden: dict[str, GoldItem]) -> list[dict[str, str]]:
    """Builds the CSV rows for manual grading from the results of `rag eval --generate`.

    Args:
        results: Contents of the results JSON.
        golden: Questions of the golden set by id.

    Returns:
        One row per question, with empty `ocena` and `komentarz`.

    Raises:
        ValueError: If the run has no model answers or a question is not in the golden set.
    """
    rows = results["rows"]
    if not any("answer" in row for row in rows):
        raise ValueError("W wynikach nie ma odpowiedzi modelu. Uruchom ewaluację z --generate.")
    missing = [row["id"] for row in rows if row["id"] not in golden]
    if missing:
        raise ValueError(f"Pytań nie ma w golden secie: {', '.join(missing)}")

    recall = f"recall@{results['config']['top_k']}"
    out = []
    for row in rows:
        item = golden[row["id"]]
        out.append(
            {
                "id": row["id"],
                "kategoria": item.category,
                "expected": item.expected,
                "pytanie": item.question,
                "oczekiwana_odpowiedz": item.answer,
                "odpowiedz_modelu": row.get("answer", ""),
                "expected_urls": " ".join(item.expected_urls),
                "refusal_ok": fmt(row.get("refusal_ok")),
                "url_ok": fmt(row.get("url_ok")),
                "citation_hit": fmt(row.get("citation_hit")),
                recall: fmt(row.get(recall)),
                "brakujace_zrodla": " | ".join(row.get("missing_sources", [])),
                "blad_llm": row.get("error", ""),
                "ocena": "",
                "komentarz": "",
            }
        )
    return out


def cmd_export(args: argparse.Namespace) -> None:
    """Runs `export`: writes `<results>_ocena.csv` next to the results.

    Args:
        args: Parsed arguments: `results`, `golden`, `force`.

    Raises:
        ValueError: If the CSV already exists and `force` is not set.
    """
    results_path = Path(args.results)
    # Not `with_suffix`: model names contain dots (qwen3.5).
    out = results_path.with_name(results_path.stem + "_ocena.csv")
    if out.exists() and not args.force:
        raise ValueError(f"{out} już istnieje i może zawierać oceny. Nadpisanie: --force")
    results = json.loads(results_path.read_text(encoding="utf-8"))
    golden_path = Path(args.golden or results["config"]["golden"])
    golden = {item.id: item for item in load_golden(golden_path)}
    rows = export_rows(results, golden)

    # utf-8-sig: Excel otherwise reads Polish letters as cp1250.
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    errors = sum(bool(row["blad_llm"]) for row in rows)
    print(f"Zapisano {out} ({len(rows)} pytań). Wypełnij kolumny `ocena` i `komentarz`.")
    if errors:
        print(f"Bez odpowiedzi (błąd LLM-a): {errors}. Tych wierszy się nie ocenia.")


def read_reviews(path: Path) -> list[dict[str, str]]:
    """Reads a graded CSV, also one saved again by a spreadsheet.

    Args:
        path: The CSV file.

    Returns:
        The rows with `ocena` normalized to one of `LABELS` or empty.

    Raises:
        ValueError: If a column is missing, or `expected` or `ocena` has an invalid value.
    """
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1250")  # Excel with Polish settings, "CSV" without UTF-8
    # A spreadsheet may save with `;`. Answers span many lines, so the text is not split by hand.
    delimiter = max(",;\t", key=text.partition("\n")[0].count)
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter)
    absent = {"id", "kategoria", "expected", "ocena"} - set(reader.fieldnames or [])
    if absent:
        raise ValueError(f"{path}: brak kolumn {', '.join(sorted(absent))}")

    rows = list(reader)
    errors = []
    for row in rows:
        row["ocena"] = (row["ocena"] or "").strip().lower().translate(_PLAIN)
        allowed = ALLOWED.get(row["expected"])
        if allowed is None:
            errors.append(f"{row['id']}: nieznane expected „{row['expected']}”")
        elif row["ocena"] and row["ocena"] not in allowed:
            errors.append(
                f"{row['id']}: ocena „{row['ocena']}” nie pasuje do expected = {row['expected']}"
                f" (dozwolone: {', '.join(sorted(allowed))})"
            )
    if errors:
        raise ValueError("\n".join(errors))
    return rows


def is_error(row: dict[str, str]) -> bool:
    """Checks if the LLM failed on the question (there is no answer; a grade is optional)."""
    return bool(row.get("blad_llm"))


def table(groups: dict[str, list[dict[str, str]]], title: str) -> list[str]:
    """Builds a Markdown table: label counts and accuracy per group.

    Args:
        groups: Rows by group name.
        title: Header of the first column.

    Returns:
        Lines of the table.
    """
    lines = [
        f"| {title} | pytań | ocenione | " + " | ".join(LABELS) + " | trafność |",
        "|---|---|---|" + "---|" * len(LABELS) + "---|",
    ]
    for name, rows in groups.items():
        graded = [r for r in rows if r["ocena"]]  # an LLM error counts once it is graded
        counts = Counter(r["ocena"] for r in graded)
        ok = sum(r["ocena"] in SUCCESS[r["expected"]] for r in graded)
        accuracy = f"{ok / len(graded):.2f}" if graded else "-"
        lines.append(
            f"| {name} | {len(rows)} | {len(graded)} | "
            + " | ".join(str(counts[label]) for label in LABELS)
            + f" | **{accuracy}** |"
        )
    return lines


def summary(rows: list[dict[str, str]], title: str) -> str:
    """Renders the summary of the manual grades.

    Args:
        rows: Rows from `read_reviews`.
        title: Name shown in the heading.

    Returns:
        The Markdown text.
    """

    def by(key: str) -> dict[str, list[dict[str, str]]]:
        return {
            name: [r for r in rows if r[key] == name] for name in sorted({r[key] for r in rows})
        }

    lines = [
        f"## Ocena ręczna · {title}",
        "",
        "Trafność = poprawna (answer) lub poprawna_odmowa (refuse/redirect) / ocenione.",
        "",
        *table({"wszystkie": rows, **by("expected")}, "expected"),
        "",
        *table(by("kategoria"), "kategoria"),
        "",
    ]
    # How much `refusal_ok` is worth: a pass by the automatic metric that a human rejected.
    mismatch = [
        r["id"]
        for r in rows
        if r["ocena"]
        and not is_error(r)
        and r.get("refusal_ok") == "1"
        and r["ocena"] not in SUCCESS[r["expected"]]
    ]
    lines.append(
        f"`refusal_ok` = ✓, a ocena ręczna = porażka: {len(mismatch)} pytań"
        + (f" ({', '.join(mismatch)})" if mismatch else "")
    )
    failed = [r["id"] for r in rows if is_error(r)]
    ungraded = [r["id"] for r in rows if is_error(r) and not r["ocena"]]
    if ungraded:
        lines.append(f"\nBłąd LLM-a, poza oceną: {len(ungraded)} ({', '.join(ungraded)})")
    if len(failed) > len(ungraded):
        counted = [i for i in failed if i not in ungraded]
        lines.append(f"\nBłąd LLM-a, oceniony ręcznie: {len(counted)} ({', '.join(counted)})")
    missing = [r["id"] for r in rows if not r["ocena"] and not is_error(r)]
    if missing:
        lines.append(f"\nBez oceny: {len(missing)} ({', '.join(missing)})")
    return "\n".join(lines) + "\n"


def cmd_summary(args: argparse.Namespace) -> None:
    """Runs `summary`: prints the report and writes it next to the CSV as `.md`.

    Args:
        args: Parsed arguments: `reviews`.
    """
    path = Path(args.reviews)
    report = summary(read_reviews(path), path.name)
    print(report)
    path.with_suffix(".md").write_text(report, encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    """Entry point; errors exit with code 1.

    Args:
        argv: Command-line arguments; `sys.argv[1:]` if None.
    """
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(required=True)
    p = sub.add_parser("export", help="wyniki JSON → CSV do ręcznej oceny")
    p.add_argument("results", help="plik eval/results/<plik>.json z przebiegu z --generate")
    p.add_argument("--golden", help="golden set (domyślnie ten z przebiegu)")
    p.add_argument("--force", action="store_true", help="nadpisz istniejący CSV")
    p.set_defaults(func=cmd_export)
    p = sub.add_parser("summary", help="podsumowanie wypełnionego CSV")
    p.add_argument("reviews", help="plik <plik>_ocena.csv")
    p.set_defaults(func=cmd_summary)
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except (OSError, ValueError, KeyError) as err:
        sys.exit(f"Błąd: {err}")


if __name__ == "__main__":
    main()
