"""Tool `sprawdz_prog`: threshold rows, name matching and CSV block sources."""

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.retrievers import BaseRetriever
from qdrant_client import QdrantClient

from rag.agent import build_agent
from rag.ingestion.loaders.table import load_table
from rag.store import upsert_parents
from rag.tools.sprawdz_prog import build_threshold_tool, find_rows, read_thresholds

PARENTS = "docs_parents"
CSV = """Wydział,Kierunek,Ostateczny_prog_punktowy
Wydział Elektroniki i Technik Informacyjnych,Elektronika,149
Wydział Budownictwa Mechaniki i Petrochemii (PW Filia w Płocku),Budownictwo,84
Wydział Inżynierii Lądowej,Budownictwo,116
Wydział Inżynierii Lądowej,Budownictwo (jednolite studia magisterskie),125
Wydział Architektury,Architecture,64
"""


class NoRetriever(BaseRetriever):
    def _get_relevant_documents(self, query, *, run_manager):
        return []


class ToolChatModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


@pytest.fixture
def progi(tmp_path, tokenizer, chunking):
    """Writes the CSV and its parents (two rows each) to an in-memory store."""
    path = tmp_path / "Progi.csv"
    path.write_text(CSV, encoding="utf-8")
    parents, _ = load_table(path, tokenizer, chunking.model_copy(update={"csv_parent_tokens": 1}))
    client = QdrantClient(location=":memory:")
    client.create_collection(PARENTS, vectors_config={})
    upsert_parents(client, PARENTS, parents)
    return client, path, parents


def _run(settings, progi, args: dict):
    client, path, _ = progi
    call = AIMessage(content="", tool_calls=[{"name": "sprawdz_prog", "args": args, "id": "1"}])
    llm = ToolChatModel(messages=iter([call, AIMessage(content="Próg to 149 [1].")]))
    tool = build_threshold_tool(client, PARENTS, path)
    agent = build_agent(settings, NoRetriever(), llm, extra_tools=[tool])
    state = agent.invoke({"messages": ["Jaki próg?"]}, {"recursion_limit": 10})
    return state["documents"], state["messages"][2].content


def test_find_rows_ignores_case_and_diacritics(progi):
    rows = read_thresholds(progi[1])

    found, similar = find_rows("  ELEKTRONIKA ", rows)

    assert [row[3] for row in found] == ["149"]
    assert similar == []


def test_find_rows_suggests_similar_names(progi):
    found, similar = find_rows("Elektronik", read_thresholds(progi[1]))

    assert found == []
    assert similar == ["Elektronika"]


def test_threshold_is_returned_with_its_csv_block_as_a_source(settings, progi):
    documents, text = _run(settings, progi, {"kierunek": "Elektronika"})

    assert "Wydział Elektroniki i Technik Informacyjnych, Elektronika: 149 pkt" in text
    assert "[1] (Progi.csv, w. " in text
    assert [d.metadata["reference"]["rows"][0] for d in documents] == [1]
    assert "149" in documents[0].page_content
    # Only the label reaches the model, not the CSV block (its other rows).
    assert "Budownictwo" not in text


def test_a_major_on_two_faculties_returns_both_rows_and_both_blocks(settings, progi):
    assert len(progi[2]) == 5  # every row is its own block

    documents, text = _run(settings, progi, {"kierunek": "Budownictwo"})

    assert "Płocku), Budownictwo: 84 pkt" in text
    assert "Wydział Inżynierii Lądowej, Budownictwo: 116 pkt" in text
    assert [d.metadata["reference"]["rows"][0] for d in documents] == [2, 3, 4]
    assert "[1] (Progi.csv, w. 2)" in text and "[3] (Progi.csv, w. 4)" in text


def test_prefix_finds_variants_of_a_major_but_not_word_fragments(progi):
    rows = read_thresholds(progi[1])

    found, _ = find_rows("budownictwo", rows)
    fragment, similar = find_rows("Budow", rows)

    assert [row[3] for row in found] == ["84", "116", "125"]
    assert found[2][2] == "Budownictwo (jednolite studia magisterskie)"
    assert fragment == []
    assert "Budownictwo" in similar


def test_full_name_with_a_suffix_finds_only_that_variant(progi):
    found, _ = find_rows("Budownictwo (jednolite studia magisterskie)", read_thresholds(progi[1]))

    assert [row[3] for row in found] == ["125"]


def test_unknown_major_returns_an_error_without_sources(settings, progi):
    documents, text = _run(settings, progi, {"kierunek": "Elektronik"})

    assert text.startswith("Błąd: nie znaleziono progu")
    assert "Podobne nazwy: Elektronika" in text
    assert documents == []
