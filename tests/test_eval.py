"""Evaluation: matching golden sources to parents, metrics, and whole runs with a fake LLM."""

import json
from pathlib import Path

import pytest
from langchain_core.documents import Document
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.runnables import RunnableLambda
from openai import OpenAIError
from qdrant_client import QdrantClient

from rag.eval import (
    GoldItem,
    behavior_ok,
    cutoffs,
    evaluate,
    generation_metrics,
    is_refusal,
    load_golden,
    recall_at_k,
    reciprocal_rank,
    resolve_source,
    resolve_sources,
    save_results,
    summarize_by,
    to_markdown,
    urls_in_answer,
)
from rag.generation import RagAnswer, build_chain
from rag.ingestion.loaders.markdown import load_markdown
from rag.ingestion.pipeline import ingest
from rag.models import Reference
from rag.retrieval import ParentRetriever
from rag.store import collection_names, fetch_parents


def parent(id: str, ref: Reference, text: str = "") -> Document:
    metadata = {"source": ref.source, "reference": ref.to_dict()}
    return Document(id=id, page_content=text, metadata=metadata)


def gold(**kwargs) -> GoldItem:
    return GoldItem(**{"id": "q", "question": "?", "answer": "!", "source_ids": [], **kwargs})


# ------------------------------------------------------------- golden sources -> stored parents


def test_resolve_pdf_page():
    parents = [
        parent("p3", Reference("a.pdf", pages=(3, 4))),
        parent("p4", Reference("a.pdf", pages=(4,))),
        parent("other", Reference("b.pdf", pages=(3,))),
    ]
    assert resolve_source("a.pdf#p3", parents) == {"p3"}
    assert resolve_source("a.pdf#p4", parents) == {"p3", "p4"}
    assert resolve_source("a.pdf#p5", parents) == set()


def test_resolve_csv_row_to_its_block():
    parents = [
        parent("first", Reference("c.csv", rows=(1, 17))),
        parent("second", Reference("c.csv", rows=(18, 38))),
    ]
    assert resolve_source("c.csv#r17", parents) == {"first"}
    assert resolve_source("c.csv#r18", parents) == {"second"}
    assert resolve_source("c.csv#r39", parents) == set()


MD = """\
# Kontakty
Wstęp, który wymienia Stypendia.

### Stypendia
Strona stypendiów.

### Projekty
Opis projektów.

#### **Procedura**
Kroki procedury.
"""


@pytest.fixture
def md_parents(tmp_path: Path, tokenizer, chunking):
    """Parents made by the real loader, in section mode or as a whole file."""

    def load(whole_file: bool) -> list[Document]:
        path = tmp_path / "k.md"
        path.write_text(MD, encoding="utf-8")
        limit = 1500 if whole_file else 1
        settings = chunking.model_copy(update={"md_whole_file_tokens": limit})
        parents, _ = load_markdown(path, tokenizer, settings)
        return [parent(p.ref.section or "FILE", p.ref, p.markdown) for p in parents]

    return load


def test_resolve_md_section(md_parents):
    parents = md_parents(whole_file=False)
    assert [p.id for p in parents] == ["Kontakty", "Kontakty > Stypendia", "Kontakty > Projekty"]

    # The introduction is a path prefix of every section, but does not contain them.
    assert resolve_source("k.md#Kontakty > Stypendia", parents) == {"Kontakty > Stypendia"}
    assert resolve_source("k.md#Kontakty", parents) == {"Kontakty"}
    # A subsection is inside its higher-level parent.
    assert resolve_source("k.md#Kontakty > Projekty > Procedura", parents) == {
        "Kontakty > Projekty"
    }
    assert resolve_source("k.md#Kontakty > Stypendium", parents) == set()


def test_resolve_md_section_in_a_whole_file(md_parents):
    parents = md_parents(whole_file=True)
    assert resolve_source("k.md#Kontakty > Projekty > Procedura", parents) == {"FILE"}
    assert resolve_source("k.md#Kontakty > Stypendium", parents) == set()


def test_unknown_sources_are_an_error():
    parents = [parent("p1", Reference("a.pdf", pages=(1,)))]
    items = [gold(source_ids=["a.pdf#p1", "a.pdf#p99"])]
    with pytest.raises(ValueError, match="a.pdf#p99"):
        resolve_sources(items, parents)


# --------------------------------------------------------------------------------- metrics


def test_recall_counts_sources_not_parents():
    relevant = [{"a"}, {"a"}, {"b", "c"}]
    assert recall_at_k(["a", "x", "c"], relevant, k=1) == pytest.approx(2 / 3)
    assert recall_at_k(["a", "x", "c"], relevant, k=3) == 1.0
    assert recall_at_k(["x"], relevant, k=3) == 0.0


def test_reciprocal_rank():
    assert reciprocal_rank(["x", "b", "a"], [{"a"}, {"b"}]) == 0.5
    assert reciprocal_rank(["x"], [{"a"}]) == 0.0


def test_cutoffs_end_with_top_k():
    assert cutoffs(5) == [1, 3, 5]
    assert cutoffs(10) == [1, 3, 5, 10]
    assert cutoffs(2) == [1, 2]


@pytest.mark.parametrize(
    "answer, refusal",
    [
        ("W dokumentach nie ma informacji o punktach [4].", True),
        ("W dokumentach nie ma tej informacji.", True),
        ("Dokumenty nie zawierają informacji o progach. Podają tylko terminy [1].", True),
        ("Zapisy trwają do 13 lipca [1]. Dokumenty nie zawierają informacji o opłatach.", False),
        ("Zasady portfolio nie są zawarte w dostarczonym kontekście.", True),
        ("Poziom matury nie jest podany, a od niego zależy wynik [1].", False),
        ("Na PW nie ma kierunku Medycyna [1].", False),
        ("Na PW nie ma kierunku Sztuczna Inteligencja, jest Informatyka [2].", False),
        ("Zgodnie z dokumentami kandydat nie ma obowiązku składać CV [1].", False),
        ("", False),
    ],
)
def test_is_refusal(answer, refusal):
    assert is_refusal(answer) is refusal


def test_urls_in_answer():
    urls = ["https://akademiki.pw.edu.pl/", "https://www.bss.pw.edu.pl/Stypendia"]
    assert urls_in_answer(
        "Zobacz https://akademiki.pw.edu.pl oraz (https://www.BSS.pw.edu.pl/Stypendia).", urls
    )
    assert urls_in_answer("https://akademiki.pw.edu.pl/. Koniec", urls[:1])
    assert not urls_in_answer("Tylko https://akademiki.pw.edu.pl/", urls)


@pytest.mark.parametrize("suffix", ["-2", "/zasady", ".html", "?id=1", "Socjalne"])
def test_longer_url_does_not_count(suffix):
    url = "https://www.bss.pw.edu.pl/Stypendia"
    assert not urls_in_answer(f"Zobacz {url}{suffix}", [url])


DOCS = [
    parent("good", Reference("a.pdf", pages=(1,))),
    parent("bad", Reference("a.pdf", pages=(2,))),
]


@pytest.mark.parametrize(
    "expected, answer, url_ok, citation_hit, ok",
    [
        ("answer", "Tak [1].", None, True, True),
        ("answer", "Tak.", None, False, False),
        ("refuse", "Nie odpowiadam.", None, None, True),
        ("refuse", "Próg to 180 [1].", None, None, False),
        ("redirect", "Zobacz stronę.", True, False, True),
        ("redirect", "Zobacz stronę [1].", False, True, False),
        ("redirect", "Zadzwoń do BPS [1].", None, True, True),
        ("redirect", "Zadzwoń do BPS [2].", None, False, False),
        ("redirect", "W dokumentach nie ma informacji o haśle [1].", None, True, False),
    ],
)
def test_behavior_ok(expected, answer, url_ok, citation_hit, ok):
    result = RagAnswer("?", answer, DOCS)
    assert behavior_ok(gold(expected=expected), result, url_ok, citation_hit) is ok


def test_generation_metrics_of_a_refusal_with_a_source_number():
    item = gold(source_ids=["a.pdf#p1"])
    result = RagAnswer("?", "W dokumentach nie ma informacji o progach [1, 2].", DOCS)
    assert generation_metrics(result, item, {"a.pdf#p1": {"good"}}) == {
        "refusal_ok": True,  # fooled by the number...
        "false_refusal": True,  # ...but this is not
        "url_ok": None,
        "citation_hit": True,
        "citation_precision": 0.5,
    }


def test_generation_metrics_that_do_not_apply_are_none():
    metrics = generation_metrics(RagAnswer("?", "Nie wiem.", DOCS), gold(expected="refuse"), {})
    assert metrics.pop("refusal_ok") is True
    assert set(metrics.values()) == {None}


def test_groups_are_averaged_separately_and_skip_none():
    rows = [
        {"expected": "answer", "refusal_ok": True, "mrr": 1.0},
        {"expected": "answer", "refusal_ok": False, "mrr": 0.5},
        {"expected": "refuse", "refusal_ok": True, "url_ok": None},
        {"expected": "refuse", "error": "timeout"},
    ]
    groups = summarize_by(rows, "expected", [1])
    assert list(groups) == ["answer", "refuse"]
    assert (groups["answer"]["refusal_ok"], groups["answer"]["mrr"]) == (0.5, 0.75)
    assert (groups["refuse"]["refusal_ok"], groups["refuse"]["mrr"]) == (1.0, None)
    assert (groups["refuse"]["questions"], groups["refuse"]["errors"]) == (2, 1)


# ------------------------------------------------------------------------------ golden set


def test_golden_set_loads():
    items = load_golden(Path(__file__).parents[1] / "eval" / "golden.jsonl")
    assert len(items) == 120
    assert {i.category for i in items} == {"easy", "calc", "complex", "ambiguous", "out_of_scope"}


def test_misspelled_field_or_missing_file_is_an_error(tmp_path):
    path = tmp_path / "g.jsonl"
    line = {"id": "q", "question": "?", "answer": "!", "source_ids": [], "expcted": "refuse"}
    path.write_text(json.dumps(line), encoding="utf-8")
    with pytest.raises(ValueError, match="expcted"):
        load_golden(path)
    with pytest.raises(ValueError, match="not found"):
        load_golden(tmp_path / "none.jsonl")


# ------------------------------------------------------------------------------ whole runs

ITEMS = [
    gold(
        id="s1",
        question="Mechatronika próg",
        source_ids=["Progi.csv#r2"],
        tags=["easy"],
    ),
    gold(
        id="o1",
        question="Strona stypendiów",
        source_ids=["k.md#Kontakty > Stypendia"],
        tags=["out_of_scope"],
        expected="redirect",
        expected_urls=["https://pw.pl/S"],
    ),
    gold(id="o2", question="Pogoda?", tags=["out_of_scope"], expected="refuse"),
]


@pytest.fixture
def retriever(tmp_path, settings, embeddings, tokenizer) -> ParentRetriever:
    (tmp_path / "k.md").write_text(MD, encoding="utf-8")
    (tmp_path / "Progi.csv").write_text(
        "kierunek,prog\nInformatyka,180\nMechatronika,150\n", encoding="utf-8"
    )
    chunking = settings.chunking.model_copy(update={"md_whole_file_tokens": 1})
    client = QdrantClient(location=":memory:")
    ingest(
        [tmp_path],
        settings.model_copy(update={"chunking": chunking, "qdrant_url": ":memory:"}),
        collection="test",
        client=client,
        embeddings=embeddings,
        tokenizer=tokenizer,
    )
    chunks_name, parents_name = collection_names("test")
    return ParentRetriever(
        client=client,
        embeddings=embeddings,
        chunks_collection=chunks_name,
        parents_collection=parents_name,
        k=2,
    )


@pytest.fixture
def resolved(retriever) -> dict[str, set[str]]:
    return resolve_sources(ITEMS, fetch_parents(retriever.client, retriever.parents_collection))


def test_retrieval_only_run(retriever, resolved, tokenizer):
    results = evaluate(ITEMS, resolved, retriever, tokenizer, top_k=2)

    first, _, refuse = results["rows"]
    assert (first["recall@1"], first["complete@2"], first["mrr"]) == (1.0, True, 1.0)
    assert first["missing_sources"] == []
    assert first["ctx_tokens"] > 0
    assert "recall@1" not in refuse
    assert results["summary"]["recall@2"] == 1.0
    assert results["summary"]["refusal_ok"] is None


def test_run_with_generation_is_saved_without_keys(
    retriever, resolved, tokenizer, settings, tmp_path
):
    answers = ["Próg to 150 [1].", "Zobacz https://pw.pl/S [1].", "Nie odpowiadam na to."]
    chain = build_chain(retriever, FakeListChatModel(responses=answers))
    results = evaluate(ITEMS, resolved, retriever, tokenizer, top_k=2, chain=chain)

    assert [row["refusal_ok"] for row in results["rows"]] == [True, True, True]
    assert results["summary"]["citation_hit"] == 1.0
    assert results["by_expected"]["answer"]["false_refusal"] == 0.0
    assert results["by_category"]["out_of_scope"]["questions"] == 2

    secret = settings.model_copy(update={"llm_api_key": "SECRET", "embed_api_key": "SECRET"})
    path = save_results(results, secret, tmp_path / "out", "g_qwen3.5:4b", {"top_k": 2})
    text = path.read_text(encoding="utf-8")
    assert "SECRET" not in text
    assert json.loads(text)["config"]["top_k"] == 2
    assert path.name.endswith("_g_qwen3.5-4b.json")
    report = path.parent / path.name.replace(".json", ".md")
    assert "| s1 | Mechatronika próg |" in report.read_text(encoding="utf-8")


def test_llm_error_keeps_retrieval_metrics(retriever, resolved, tokenizer):
    chain = build_chain(retriever, FakeListChatModel(responses=["Próg to 150 [1]."]))

    def fail_on_second(question: str) -> RagAnswer:
        if question == ITEMS[1].question:
            raise OpenAIError("timeout")
        return chain.invoke(question)

    results = evaluate(
        ITEMS, resolved, retriever, tokenizer, top_k=2, chain=RunnableLambda(fail_on_second)
    )

    failed = results["rows"][1]
    assert "timeout" in failed["error"]
    assert failed["recall@2"] == 1.0
    assert "refusal_ok" not in failed
    assert results["summary"]["errors"] == 1
    assert "(błąd LLM-a)" in to_markdown(results, "t")
