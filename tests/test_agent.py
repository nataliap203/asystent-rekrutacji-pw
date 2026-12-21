"""Agent: shared source numbering, tool calls, thread memory and the step limit."""

import pytest
from langchain_core.documents import Document
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.retrievers import BaseRetriever
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import Field
from qdrant_client import QdrantClient

from rag.agent import answer, build_agent
from rag.eval import GoldItem, evaluate
from rag.ingestion.loaders.table import load_table
from rag.models import Parent, Reference
from rag.store import upsert_parents
from rag.tools.sources import number_sources
from rag.tools.sprawdz_prog import THRESHOLDS_FILE


def _doc(doc_id: str, text: str, ref: Reference) -> Document:
    return Document(id=doc_id, page_content=text, metadata={"reference": ref.to_dict()})


IRK = _doc("a", "Rejestracja w IRK trwa do 10 lipca.", Reference("Studia.pdf", pages=(3,)))
DZIEKANAT = _doc("b", "Dziekanat jest otwarty od 8 do 15.", Reference("Kontakty.md", section="D"))
OPLATY = _doc("c", "Opłata rekrutacyjna to 200 zł.", Reference("Studia.pdf", pages=(5,)))


class ScriptedRetriever(BaseRetriever):
    """Returns the next scripted result on every call."""

    results: list[list[Document]]
    calls: list[str] = Field(default_factory=list)

    def _get_relevant_documents(self, query, *, run_manager):
        self.calls.append(query)
        return self.results[len(self.calls) - 1]


class ToolChatModel(GenericFakeChatModel):
    """Fake chat model that accepts `bind_tools`; the replies are scripted."""

    def bind_tools(self, tools, **kwargs):
        return self


def _search(query: str, call_id: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": "szukaj_w_dokumentach", "args": {"zapytanie": query}, "id": call_id}],
    )


def _llm(*messages: AIMessage) -> ToolChatModel:
    return ToolChatModel(messages=iter(messages))


def test_number_sources_continues_numbering_and_skips_known_documents():
    text, new = number_sources([IRK, DZIEKANAT], [DZIEKANAT, OPLATY])

    assert new == [OPLATY]
    assert text.startswith("[2] (Kontakty.md, D)")
    assert "\n\n[3] (Studia.pdf, s. 5)" in text


def test_sources_are_numbered_across_searches_and_deduplicated(settings):
    retriever = ScriptedRetriever(results=[[IRK, DZIEKANAT], [DZIEKANAT, OPLATY]])
    llm = _llm(
        _search("rejestracja", "1"),
        _search("opłata", "2"),
        AIMessage(content="Rejestracja do 10 lipca [1], opłata 200 zł [3]."),
    )

    agent = build_agent(settings, retriever, llm)

    result = answer(agent, settings, "Kiedy rejestracja i ile opłata?")

    assert result.documents == [IRK, DZIEKANAT, OPLATY]
    assert result.citations == [1, 3]
    assert result.cited_ids == ["Studia.pdf#p3", "Studia.pdf#p5"]
    assert [c["args"]["zapytanie"] for c in result.tool_calls] == ["rejestracja", "opłata"]


def test_answer_without_searching_has_no_sources(settings):
    retriever = ScriptedRetriever(results=[])
    llm = _llm(AIMessage(content="Cześć! W czym mogę pomóc?"))

    result = answer(build_agent(settings, retriever, llm), settings, "Cześć")

    assert result.documents == []
    assert result.tool_calls == []
    assert not result.answered_from_context


def test_thread_memory_is_shared_within_a_thread_only(settings):
    retriever = ScriptedRetriever(results=[[IRK]])
    llm = _llm(
        _search("rejestracja", "1"),
        AIMessage(content="Do 10 lipca [1]."),
        AIMessage(content="Tak, to ten sam termin [1]."),
        AIMessage(content="Nie wiem."),
    )
    agent = build_agent(settings, retriever, llm, checkpointer=InMemorySaver())
    thread = {"configurable": {"thread_id": "t1"}}

    first = answer(agent, settings, "Kiedy rejestracja?", thread)
    second = answer(agent, settings, "A dla studiów II stopnia?", thread)
    other = answer(agent, settings, "Cokolwiek", {"configurable": {"thread_id": "t2"}})

    assert first.citations == [1]
    # The turn did not search, the source is still there.
    assert [d.id for d in second.documents] == ["a"]
    assert second.citations == [1]
    assert second.tool_calls == []  # only this turn's calls
    assert other.documents == []


def test_search_limit_blocks_extra_searches_and_the_agent_still_answers(settings):
    retriever = ScriptedRetriever(results=[[IRK], [OPLATY], [DZIEKANAT]])
    llm = _llm(
        _search("a", "1"),
        _search("b", "2"),
        _search("c", "3"),
        AIMessage(content="Rejestracja do 10 lipca [1]."),
    )
    limited = settings.model_copy(update={"search_limit": 2})

    result = answer(build_agent(limited, retriever, llm), limited, "pytanie")

    assert retriever.calls == ["a", "b"]  # the third search was refused
    assert result.citations == [1]


def test_running_out_of_steps_is_an_error(settings):
    retriever = ScriptedRetriever(results=[[IRK]] * 20)
    llm = _llm(*[_search("q", str(i)) for i in range(20)])
    short = settings.model_copy(update={"recursion_limit": 4})

    with pytest.raises(RuntimeError, match="4 krokach"):
        answer(build_agent(short, retriever, llm), short, "pytanie")


def test_agent_runs_through_evaluate(settings, tokenizer):
    retriever = ScriptedRetriever(results=[[IRK]] * 2)
    llm = _llm(_search("rejestracja", "1"), AIMessage(content="Do 10 lipca [1]."))
    agent = build_agent(settings, retriever, llm)
    item = GoldItem(id="q1", question="Kiedy rejestracja?", answer="10 lipca", source_ids=[])

    def answerer(question: str):
        return answer(agent, settings, question)

    results = evaluate([item], {}, retriever, tokenizer, top_k=5, answerer=answerer)

    row = results["rows"][0]
    assert "error" not in row
    assert row["citations"] == [1]
    assert row["tool_calls"] == [
        {"name": "szukaj_w_dokumentach", "args": {"zapytanie": "rejestracja"}}
    ]
    assert row["retrieved"] == ["Studia.pdf, s. 3"]


def test_missing_exam_result_is_an_error_for_the_model_to_ask_about(settings):
    """The calculator refuses incomplete data; the agent relays it as a question."""
    call = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "oblicz_punkty",
                "args": {
                    "kierunek": "Elektronika",
                    "system": "matura",
                    "przedmioty": [{"kod": "MAT", "wynik": 80}, {"kod": "FIZ", "wynik": 70}],
                },
                "id": "1",
            }
        ],
    )
    llm = _llm(call, AIMessage(content="Podaj wynik z języka obcego."))
    agent = build_agent(
        settings,
        ScriptedRetriever(results=[]),
        llm,
        client=QdrantClient(location=":memory:"),
        parents_collection="docs_parents",
        checkpointer=InMemorySaver(),
    )
    thread = {"configurable": {"thread_id": "t"}}

    result = answer(agent, settings, "Ile mam punktów na Elektronikę? Mat 80, fiz 70", thread)

    tool_message = agent.get_state(thread).values["messages"][-2]
    assert tool_message.text.startswith("Błąd:")
    assert [c["name"] for c in result.tool_calls] == ["oblicz_punkty"]
    assert result.documents == []  # nothing was computed, so no sources
    assert result.answer == "Podaj wynik z języka obcego."


def test_all_tools_share_one_numbering_in_a_thread(settings, tokenizer, chunking, tmp_path):
    """Search, score and threshold in one turn: `[n]` runs through all of them."""
    pdf = "Studia stacjonarne I stopnia oraz jednolite studia magisterskie 2026_2027.pdf"
    path = tmp_path / THRESHOLDS_FILE
    path.write_text(
        "Wydział,Kierunek,Ostateczny_prog_punktowy\n"
        "Wydział Elektroniki i Technik Informacyjnych,Elektronika,149\n",
        encoding="utf-8",
    )
    client = QdrantClient(location=":memory:")
    client.create_collection("docs_parents", vectors_config={})
    csv_parents, _ = load_table(path, tokenizer, chunking)
    pages = {17: "Wzór na PK.", 18: "Przeliczanie ocen.", 20: "Tabela wag."}
    upsert_parents(
        client,
        "docs_parents",
        [Parent(Reference(pdf, pages=(n,)), n, text) for n, text in pages.items()] + csv_parents,
    )
    points = {
        "kierunek": "Elektronika",
        "system": "matura",
        "forma": "stacjonarne",
        "miejsce": "Warszawa",
        "przedmioty": [
            {"kod": "MAT", "wynik": 80},
            {"kod": "FIZ", "wynik": 60},
            {"kod": "JO", "wynik": 70, "poziom": "podstawowy"},
        ],
    }
    llm = _llm(
        _search("termin rejestracji", "1"),
        AIMessage(content="", tool_calls=[{"name": "oblicz_punkty", "args": points, "id": "2"}]),
        AIMessage(
            content="",
            tool_calls=[{"name": "sprawdz_prog", "args": {"kierunek": "Elektronika"}, "id": "3"}],
        ),
        AIMessage(content="Rejestracja do 10 lipca [1]. PK 148,75 [2][3], próg 149 [4]."),
    )
    settings = settings.model_copy(update={"data_dir": tmp_path})
    agent = build_agent(
        settings,
        ScriptedRetriever(results=[[IRK]]),
        llm,
        client=client,
        parents_collection="docs_parents",
    )

    result = answer(agent, settings, "Kiedy rejestracja, ile mam PK i czy wystarczy?")

    assert [c["name"] for c in result.tool_calls] == [
        "szukaj_w_dokumentach",
        "oblicz_punkty",
        "sprawdz_prog",
    ]
    assert [d.page_content for d in result.documents[:3]] == [
        IRK.page_content,
        "Wzór na PK.",
        "Tabela wag.",
    ]
    assert result.documents[3].metadata["reference"]["source"] == THRESHOLDS_FILE
    assert result.citations == [1, 2, 3, 4]
    assert len(result.documents) == 4  # no source was added twice


def _tool_names(agent) -> set[str]:
    return set(agent.nodes["tools"].bound.tools_by_name)


def test_score_and_threshold_tools_need_the_store(settings):
    retriever = ScriptedRetriever(results=[])
    client = QdrantClient(location=":memory:")

    without = build_agent(settings, retriever, _llm())
    with_store = build_agent(
        settings, retriever, _llm(), client=client, parents_collection="docs_parents"
    )

    assert _tool_names(without) == {"szukaj_w_dokumentach"}
    assert _tool_names(with_store) == {"szukaj_w_dokumentach", "oblicz_punkty", "sprawdz_prog"}
