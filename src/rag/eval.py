"""Automatic evaluation of retrieval and (optionally) generation on the golden set.

Golden set format (JSONL, one object per line):
    {"id": "x1", "question": "...", "answer": "...", "source_ids": ["file.pdf#p17"],
     "tags": ["complex", "calc"], "expected": "answer", "expected_urls": []}

`source_ids` name single pages, CSV rows and MD sections, while retrieval returns whole parents.
Each source is therefore first resolved to the stored parents that contain it
(`resolve_sources`), so the golden set does not depend on the chunking settings.

Retrieval metrics (questions with `source_ids`; k counts parents):
- recall@k: share of the expected sources contained in the top k parents,
- complete@k: whether all expected sources are there (largest k only),
- mrr: 1 / rank of the first relevant parent, 0 if there is none,
- ctx_tokens: size of the retrieved context (all questions); read recall next to this cost.

Generation metrics:
- refusal_ok: behavior matches `expected` (see `behavior_ok`),
- false_refusal: an `answer` question got "the documents do not say", even with a source number
  attached; lower is better,
- url_ok: the answer contains all `expected_urls`,
- citation_hit: a cited parent contains an expected source,
- citation_precision: share of the cited parents that contain an expected source,
- latency_s: retrieval + generation.

None of them checks whether the answer is true. A metric that does not apply to a question is
None and is left out of the means.
"""

import json
import re
import statistics
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Literal

from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from langchain_core.runnables import Runnable
from openai import OpenAIError
from pydantic import BaseModel, ConfigDict
from tokenizers import Tokenizer

from rag.config import Settings
from rag.generation import RagAnswer
from rag.ingestion.loaders.markdown import MD_HEADING
from rag.models import Reference
from rag.tokens import count_tokens

# Calibrated on the manual grades of E1: matches all 61 answers graded `zbedna_odmowa`.
# "Na PW nie ma kierunku X" is a valid answer, so "nie ma" alone is not enough.
_REFUSAL = re.compile(
    r"\b(?:nie ma|brak(?:uje)?|nie zawiera\w*|nie podaj\w*|nie znalaz\w*|nie znajduj\w*)\s+"
    r"(?:(?:\w+\s+){0,3}informacj\w+|(?:\w+\s+)?odpowiedzi|danych)\b"
    r"|\bnie (?:są|jest|został\w*) (?:zawart|podan|opisan)\w+ we?\b",
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s")


class GoldItem(BaseModel):
    """One question of the golden set.

    Attributes:
        id: Question id, e.g. `"x1"`.
        question: The question.
        answer: Expected answer (for manual grading; not used by the metrics).
        source_ids: Sources needed for the answer; empty if the documents do not cover it.
        tags: Tags; the first one is the category.
        expected: Expected behavior: answer, send the user elsewhere, or refuse.
        expected_urls: Addresses that a `redirect` answer must contain.
    """

    # A misspelled `expected` key must not silently become the default "answer".
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    question: str
    answer: str
    source_ids: list[str]
    tags: list[str] = []
    expected: Literal["answer", "redirect", "refuse"] = "answer"
    expected_urls: list[str] = []

    @property
    def category(self) -> str:
        """The first tag (easy, calc, complex, ambiguous, out_of_scope)."""
        return self.tags[0] if self.tags else "-"


def load_golden(path: Path) -> list[GoldItem]:
    """Loads a golden set, skipping blank lines.

    Args:
        path: JSONL file.

    Returns:
        The questions in file order.

    Raises:
        ValueError: If the file is missing or empty, or a line does not match `GoldItem`.
    """
    if not path.is_file():
        raise ValueError(f"Golden set not found: {path}")
    lines = path.read_text(encoding="utf-8").splitlines()
    items = [GoldItem.model_validate_json(line) for line in lines if line.strip()]
    if not items:
        raise ValueError(f"Golden set is empty: {path}")
    return items


# ------------------------------------------------------------- golden sources -> stored parents


def _contains(parent: Document, locator: str) -> bool:
    """Checks if a parent of the right file contains a finer CSV row or MD section."""
    ref = Reference.from_dict(parent.metadata["reference"])
    if ref.pages:
        return False  # pages are matched exactly
    if ref.rows:
        row = re.fullmatch(r"r(\d+)", locator)
        return row is not None and ref.rows[0] <= int(row[1]) <= ref.rows[1]
    if ref.section and not locator.startswith(f"{ref.section} > "):
        return False
    # The path alone is not enough: the introduction of a file is a separate parent "A", which
    # does not contain the section "A > B".
    title = locator.rsplit(" > ", 1)[-1]
    headings = (MD_HEADING.match(line) for line in parent.page_content.splitlines())
    return any(h is not None and h[2].strip("*_ ") == title for h in headings)


def resolve_source(source_id: str, parents: list[Document]) -> set[str]:
    """Finds the parents that contain a golden-set source.

    A parent with exactly this identifier wins; otherwise wider parents are checked: a block of
    CSV rows, a higher-level MD section or a whole MD file.

    A PDF page can belong to several parents (a table merged with the previous page and the rest
    of the page). Any of them counts, which slightly overestimates recall.

    Args:
        source_id: Identifier such as `file.pdf#p3`, `file.csv#r18` or `file.md#A > B`.
        parents: All stored parents.

    Returns:
        Ids of the matching parents; empty if there are none.
    """
    source, _, locator = source_id.partition("#")
    candidates = [p for p in parents if p.metadata["source"] == source]
    exact = {
        str(p.id)
        for p in candidates
        if source_id in Reference.from_dict(p.metadata["reference"]).ids
    }
    return exact or {str(p.id) for p in candidates if _contains(p, locator)}


def resolve_sources(items: list[GoldItem], parents: list[Document]) -> dict[str, set[str]]:
    """Resolves all sources of the golden set.

    Args:
        items: Questions.
        parents: All stored parents (see `store.fetch_parents`).

    Returns:
        Ids of the matching parents for every source id.

    Raises:
        ValueError: If a source is in no parent. Counting it as a miss would silently lower
            recall, while the cause is a typo or an incomplete ingest.
    """
    source_ids = dict.fromkeys(sid for item in items for sid in item.source_ids)
    resolved = {sid: resolve_source(sid, parents) for sid in source_ids}
    missing = [sid for sid, ids in resolved.items() if not ids]
    if missing:
        raise ValueError(
            "Golden-set sources not found in the store (typo or incomplete ingest?):\n"
            + "\n".join(f"  {sid}" for sid in missing)
        )
    return resolved


# --------------------------------------------------------------------------------- metrics


def recall_at_k(retrieved: list[str], relevant: list[set[str]], k: int) -> float:
    """Computes the share of expected sources found in the top k parents.

    Args:
        retrieved: Ids of the retrieved parents, best first.
        relevant: For each expected source, ids of the parents containing it; not empty.
        k: Number of parents to consider.

    Returns:
        A value from 0 to 1.
    """
    top = set(retrieved[:k])
    return sum(bool(ids & top) for ids in relevant) / len(relevant)


def reciprocal_rank(retrieved: list[str], relevant: list[set[str]]) -> float:
    """Computes 1 / rank of the first parent containing any expected source.

    Args:
        retrieved: Ids of the retrieved parents, best first.
        relevant: For each expected source, ids of the parents containing it.

    Returns:
        A value from 0 (nothing relevant) to 1.
    """
    wanted = set().union(*relevant)
    return next((1 / rank for rank, pid in enumerate(retrieved, start=1) if pid in wanted), 0.0)


def is_refusal(answer: str) -> bool:
    """Checks if the first sentence says that the documents lack the information.

    Source numbers do not matter: "W dokumentach nie ma informacji o X [4]." is a refusal. Only
    the first sentence counts, because a real answer may end with such a remark. A refusal in
    quite different words is missed.

    Args:
        answer: Text of the answer.

    Returns:
        True for a refusal.
    """
    return bool(_REFUSAL.search(_SENTENCE_END.split(answer.strip(), maxsplit=1)[0]))


def urls_in_answer(answer: str, urls: list[str]) -> bool:
    """Checks if the answer contains every expected address.

    Case and a trailing slash are ignored. A longer address does not count, so an invented
    subpage is not accepted.

    Args:
        answer: Text of the answer.
        urls: Expected addresses.

    Returns:
        True if all of them are present.
    """
    return all(
        re.search(
            re.escape(url.rstrip("/")) + r"/?(?![\w/%-]|[.?#&=]\w)", answer, flags=re.IGNORECASE
        )
        for url in urls
    )


def behavior_ok(
    item: GoldItem, result: RagAnswer, url_ok: bool | None, citation_hit: bool | None
) -> bool:
    """Checks if the answer behaves as `item.expected` says.

    Args:
        item: The question.
        result: The answer.
        url_ok: Result of `urls_in_answer`; None if no addresses are expected.
        citation_hit: Whether an expected source is cited; None if none are expected.

    Returns:
        For `answer`: the context is cited. For `refuse`: nothing is cited. For `redirect`: all
        addresses are given or, if the question has none (the contact is a phone or an office),
        the expected source is cited and the answer is not a refusal.
    """
    if item.expected == "answer":
        return result.answered_from_context
    if item.expected == "refuse":
        return not result.answered_from_context
    if url_ok is not None:
        return url_ok
    return bool(citation_hit) and not is_refusal(result.answer)


def retrieval_metrics(
    documents: list[Document], item: GoldItem, resolved: dict[str, set[str]], ks: list[int]
) -> dict[str, Any]:
    """Computes the retrieval metrics of one question.

    Args:
        documents: Retrieved parents, best first.
        item: The question.
        resolved: Result of `resolve_sources`.
        ks: Cut-offs for recall; `complete@k` uses the largest one.

    Returns:
        The metrics and `missing_sources` (for error analysis); empty without `source_ids`.
    """
    if not item.source_ids:
        return {}
    retrieved = [str(doc.id) for doc in documents]
    relevant = [resolved[sid] for sid in item.source_ids]
    top = set(retrieved[: max(ks)])
    missing = [sid for sid in item.source_ids if not resolved[sid] & top]
    return {
        **{f"recall@{k}": recall_at_k(retrieved, relevant, k) for k in ks},
        f"complete@{max(ks)}": not missing,
        "mrr": reciprocal_rank(retrieved, relevant),
        "missing_sources": missing,
    }


def generation_metrics(
    result: RagAnswer, item: GoldItem, resolved: dict[str, set[str]]
) -> dict[str, Any]:
    """Computes the generation metrics of one question (without latency).

    Args:
        result: The answer.
        item: The question.
        resolved: Result of `resolve_sources`.

    Returns:
        The metrics; None for those that do not apply.
    """
    url_ok = urls_in_answer(result.answer, item.expected_urls) if item.expected_urls else None
    citation_hit = citation_precision = None
    if item.source_ids:
        relevant = set().union(*(resolved[sid] for sid in item.source_ids))
        hits = [str(result.documents[n - 1].id) in relevant for n in result.citations]
        citation_hit = any(hits)
        citation_precision = statistics.mean(hits) if hits else None
    return {
        "refusal_ok": behavior_ok(item, result, url_ok, citation_hit),
        "false_refusal": is_refusal(result.answer) if item.expected == "answer" else None,
        "url_ok": url_ok,
        "citation_hit": citation_hit,
        "citation_precision": citation_precision,
    }


# ------------------------------------------------------------------------------------- run


def cutoffs(top_k: int) -> list[int]:
    """Returns the k values for recall: 1, 3 and 5 below `top_k`, and `top_k` itself.

    Args:
        top_k: Number of retrieved parents.

    Returns:
        Ascending cut-offs.
    """
    return [k for k in (1, 3, 5) if k < top_k] + [top_k]


def evaluate(
    items: Iterable[GoldItem],
    resolved: dict[str, set[str]],
    retriever: BaseRetriever,
    tokenizer: Tokenizer,
    top_k: int,
    chain: Runnable[str, RagAnswer] | None = None,
) -> dict[str, Any]:
    """Runs the questions and computes all metrics.

    With `chain`, retrieval is measured on the documents the model actually received. A failed
    LLM call does not stop the run: the row gets `error` and only retrieval metrics.

    Args:
        items: Questions (may be wrapped in a progress bar).
        resolved: Result of `resolve_sources`.
        retriever: Retriever returning up to `top_k` parents; the chain should use the same one.
        tokenizer: Tokenizer for `ctx_tokens`.
        top_k: Number of retrieved parents.
        chain: Result of `build_chain`; None evaluates retrieval only.

    Returns:
        `rows` (one per question), `summary`, `by_expected` and `by_category`.
    """
    ks = cutoffs(top_k)
    rows: list[dict[str, Any]] = []
    for item in items:
        row: dict[str, Any] = {
            "id": item.id,
            "question": item.question,
            "tags": item.tags,
            "category": item.category,
            "expected": item.expected,
        }
        rows.append(row)
        if chain is None:
            documents = retriever.invoke(item.question)
        else:
            start = time.perf_counter()
            try:
                result = chain.invoke(item.question)
            except OpenAIError as err:
                row["error"] = f"{type(err).__name__}: {err}"
                try:
                    documents = retriever.invoke(item.question)
                except OpenAIError:  # the embedding endpoint is down too
                    continue
            else:
                documents = result.documents
                row |= {
                    "answer": result.answer,
                    "citations": result.citations,
                    "latency_s": round(time.perf_counter() - start, 2),
                    **generation_metrics(result, item, resolved),
                }
        row["retrieved"] = [
            Reference.from_dict(doc.metadata["reference"]).label for doc in documents
        ]
        row["ctx_tokens"] = sum(count_tokens(doc.page_content, tokenizer) for doc in documents)
        row |= retrieval_metrics(documents, item, resolved, ks)
    return {
        "rows": rows,
        "summary": summarize(rows, ks),
        "by_expected": summarize_by(rows, "expected", ks),
        "by_category": summarize_by(rows, "category", ks),
    }


def summarize(rows: list[dict[str, Any]], ks: list[int]) -> dict[str, Any]:
    """Averages the metrics over the questions they apply to.

    Args:
        rows: Rows from `evaluate`.
        ks: Cut-offs used in the run.

    Returns:
        Number of `questions` and `errors`, then the means (None if a metric never applies).
    """
    metrics = [
        *(f"recall@{k}" for k in ks),
        f"complete@{max(ks)}",
        "mrr",
        "ctx_tokens",
        "refusal_ok",
        "false_refusal",
        "url_ok",
        "citation_hit",
        "citation_precision",
        "latency_s",
    ]
    summary: dict[str, Any] = {
        "questions": len(rows),
        "errors": sum("error" in row for row in rows),
    }
    for metric in metrics:
        values = [float(row[metric]) for row in rows if row.get(metric) is not None]
        summary[metric] = round(statistics.mean(values), 3) if values else None
    return summary


def summarize_by(rows: list[dict[str, Any]], key: str, ks: list[int]) -> dict[str, dict[str, Any]]:
    """Summarizes groups of questions separately.

    Args:
        rows: Rows from `evaluate`.
        key: Row field to group by: `"expected"` or `"category"`.
        ks: Cut-offs used in the run.

    Returns:
        A summary per group, sorted by group name.
    """
    names = sorted({row[key] for row in rows})
    return {name: summarize([row for row in rows if row[key] == name], ks) for name in names}


# ---------------------------------------------------------------------------------- output


def format_cell(value: Any) -> str:
    """Formats a metric value for a table.

    Args:
        value: Number, bool or None.

    Returns:
        Short text, `"-"` for None.
    """
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "✓" if value else "✗"
    if isinstance(value, float):
        return f"{value:.0f}" if value >= 100 else f"{value:.2f}"
    return str(value)


def summary_table(results: dict[str, Any], group: str) -> list[list[str]]:
    """Lays out the means as a table: metrics in rows, the whole set and groups in columns.

    Args:
        results: Result of `evaluate`.
        group: `"by_expected"` or `"by_category"`.

    Returns:
        Rows of cells, header first; metrics not computed in this run are skipped.
    """
    columns = {"razem": results["summary"], **results[group]}
    table = [["metryka", *columns]]
    for metric, total in results["summary"].items():
        if total is not None:
            table.append([metric, *(format_cell(column[metric]) for column in columns.values())])
    return table


def _markdown_table(table: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(cell.replace("|", "\\|") for cell in row) + " |" for row in table]
    return [lines[0], "|" + "---|" * len(table[0]), *lines[1:], ""]


def to_markdown(results: dict[str, Any], title: str) -> str:
    """Renders a report: means by `expected` and by category, then every question.

    Args:
        results: Result of `evaluate`.
        title: Report title.

    Returns:
        The Markdown text.
    """
    summary = results["summary"]
    metrics = [m for m in summary if m not in ("questions", "errors") and summary[m] is not None]
    questions = [["id", "pytanie", *metrics]]
    for row in results["rows"]:
        name = row["question"] + (" (błąd LLM-a)" if "error" in row else "")
        questions.append([row["id"], name, *(format_cell(row.get(m)) for m in metrics)])
    lines = [
        f"# {title}",
        "",
        "## Średnie według `expected`",
        "",
        *_markdown_table(summary_table(results, "by_expected")),
        "## Średnie według kategorii",
        "",
        *_markdown_table(summary_table(results, "by_category")),
        "## Pytania",
        "",
        *_markdown_table(questions),
    ]
    return "\n".join(lines)


def save_results(
    results: dict[str, Any],
    settings: Settings,
    out_dir: Path,
    label: str,
    run: dict[str, Any],
) -> Path:
    """Writes the results to `<timestamp>_<label>.json` and a report next to it (`.md`).

    Args:
        results: Result of `evaluate`.
        settings: Settings stored with the results, without API keys.
        out_dir: Output directory, created if missing.
        label: Name of the run; characters unsafe in file names are replaced.
        run: Actual parameters of the run; they override the settings (e.g. `top_k`).

    Returns:
        Path of the JSON file.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{time.strftime('%Y%m%d-%H%M%S')}_{re.sub(r'[^\w.-]+', '-', label)}"
    config = settings.model_dump(mode="json", exclude={"llm_api_key", "embed_api_key"}) | run
    path = out_dir / f"{stem}.json"
    path.write_text(
        json.dumps({"config": config, **results}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    # Not `with_suffix`: model names contain dots (qwen3.5).
    (out_dir / f"{stem}.md").write_text(to_markdown(results, stem), encoding="utf-8")
    return path
