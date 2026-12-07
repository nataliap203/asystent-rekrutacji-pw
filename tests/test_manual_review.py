"""Manual review script: export of eval results to CSV and the summary of the grades."""

import csv
import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts" / "manual_review.py"
spec = importlib.util.spec_from_file_location("manual_review", SCRIPT)
manual_review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manual_review)

GOLDEN = [
    {
        "id": "s1",
        "question": "Próg?",
        "answer": "180",
        "source_ids": ["p.csv#r2"],
        "tags": ["easy"],
    },
    {
        "id": "o1",
        "question": "Stypendia?",
        "answer": "Zobacz BSS",
        "source_ids": [],
        "tags": ["out_of_scope"],
        "expected": "redirect",
        "expected_urls": ["https://bss.pw.edu.pl"],
    },
    {
        "id": "o2",
        "question": "Pogoda?",
        "answer": "Odmowa",
        "source_ids": [],
        "tags": ["out_of_scope"],
        "expected": "refuse",
    },
]


@pytest.fixture
def results(tmp_path: Path) -> Path:
    golden = tmp_path / "golden.jsonl"
    golden.write_text("\n".join(json.dumps(g, ensure_ascii=False) for g in GOLDEN), "utf-8")
    rows = [
        {
            "id": "s1",
            "expected": "answer",
            "answer": "Nie ma informacji [1].\nDruga linia.",
            "refusal_ok": True,
            "citation_hit": True,
            "recall@3": 1.0,
            "missing_sources": [],
        },
        {"id": "o1", "expected": "redirect", "error": "APITimeoutError: timeout"},
        {"id": "o2", "expected": "refuse", "answer": "Nie wiem.", "refusal_ok": True},
    ]
    path = tmp_path / "20261207_golden_docs_qwen3.5-9b.json"
    config = {"golden": str(golden), "top_k": 3, "generate": True}
    path.write_text(json.dumps({"config": config, "rows": rows}), "utf-8")
    return path


def exported(results: Path) -> Path:
    manual_review.main(["export", str(results)])
    return results.with_name(results.stem + "_ocena.csv")


def grade(path: Path, grades: dict[str, str], delimiter: str = ",") -> None:
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        row["ocena"] = grades.get(row["id"], "")
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)


def test_export_uses_the_golden_set_of_the_run(results):
    path = exported(results)
    assert path.name == "20261207_golden_docs_qwen3.5-9b_ocena.csv"
    with path.open(encoding="utf-8-sig", newline="") as f:
        first, failed, _ = csv.DictReader(f)
    assert first["oczekiwana_odpowiedz"] == "180"
    assert first["odpowiedz_modelu"] == "Nie ma informacji [1].\nDruga linia."
    assert (first["refusal_ok"], first["recall@3"], first["kategoria"]) == ("1", "1.00", "easy")
    assert failed["blad_llm"].startswith("APITimeoutError")
    assert failed["expected_urls"] == "https://bss.pw.edu.pl"


def test_export_does_not_overwrite_grades(results):
    exported(results)
    with pytest.raises(SystemExit, match="--force"):
        manual_review.main(["export", str(results)])
    manual_review.main(["export", str(results), "--force"])


def test_export_needs_answers(results):
    data = json.loads(results.read_text("utf-8"))
    for row in data["rows"]:
        row.pop("answer", None)
    results.write_text(json.dumps(data), "utf-8")
    with pytest.raises(SystemExit, match="--generate"):
        manual_review.main(["export", str(results)])


def test_summary_of_a_spreadsheet_csv(results):
    path = exported(results)
    grade(path, {"s1": "Zbędna odmowa", "o2": "poprawna_odmowa"}, delimiter=";")
    manual_review.main(["summary", str(path)])

    report = path.with_suffix(".md").read_text("utf-8")
    assert "| wszystkie | 3 | 2 | 0 | 1 | 1 | 0 | **0.50** |" in report
    assert "porażka: 1 pytań (s1)" in report  # refusal_ok passed, a human did not
    assert "Błąd LLM-a, poza oceną: 1 (o1)" in report
    assert "Bez oceny" not in report


def test_grade_must_fit_expected(results):
    path = exported(results)
    grade(path, {"o2": "poprawna"})
    with pytest.raises(SystemExit, match="o2"):
        manual_review.main(["summary", str(path)])
