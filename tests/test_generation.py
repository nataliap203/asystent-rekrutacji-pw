"""Generation: prompt context, citation parsing, and the whole chain with a fake LLM."""

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.documents import Document
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.retrievers import BaseRetriever

from rag.generation import build_chain, cited_numbers, format_context
from rag.models import Reference

DOCS = [
    Document(
        page_content="Dziekanat jest otwarty od 8 do 15.",
        metadata={"reference": Reference("Kontakty.md", section="Dziekanat").to_dict()},
    ),
    Document(
        page_content="Rejestracja w IRK trwa do 10 lipca.",
        metadata={"reference": Reference("Studia.pdf", pages=(3, 4)).to_dict()},
    ),
]


class StaticRetriever(BaseRetriever):
    documents: list[Document]

    def _get_relevant_documents(self, query, *, run_manager):
        return self.documents


def test_format_context_numbers_sources_with_labels():
    context = format_context(DOCS)
    assert context.startswith("[1] (Kontakty.md, Dziekanat)\nDziekanat jest otwarty")
    assert "\n\n[2] (Studia.pdf, s. 3–4)\nRejestracja" in context


def test_cited_numbers_keeps_valid_distinct_in_order():
    assert cited_numbers("A [2]. B [1][2]. C [7] [0].", n_sources=2) == [2, 1]
    assert cited_numbers("Brak informacji.", n_sources=2) == []


def test_cited_numbers_reads_grouped_markers():
    assert cited_numbers("A [2, 4]. B [1,2]. C [9, 3].", n_sources=4) == [2, 4, 1, 3]


def test_chain_answers_with_citations():
    llm = FakeListChatModel(responses=["Rejestracja trwa do 10 lipca [2]."])
    chain = build_chain(StaticRetriever(documents=DOCS), llm)

    result = chain.invoke("Do kiedy rejestracja?")

    assert result.question == "Do kiedy rejestracja?"
    assert result.documents == DOCS
    assert result.citations == [2]
    assert result.cited_ids == ["Studia.pdf#p3", "Studia.pdf#p4"]
    assert result.answered_from_context


def test_chain_sends_context_and_question_to_llm():
    llm = FakeListChatModel(responses=["ok"])
    seen = []
    chain = build_chain(StaticRetriever(documents=DOCS), llm)

    chain.invoke("Do kiedy rejestracja?", config={"callbacks": [_Recorder(seen)]})

    prompt = seen[0]
    assert "Do kiedy rejestracja?" in prompt
    assert "[2] (Studia.pdf, s. 3–4)" in prompt


def test_answer_without_markers_is_a_refusal():
    llm = FakeListChatModel(responses=["W dokumentach nie ma tej informacji."])
    result = build_chain(StaticRetriever(documents=DOCS), llm).invoke("Ile kosztuje akademik?")
    assert not result.answered_from_context
    assert result.cited_ids == []


class _Recorder(BaseCallbackHandler):
    def __init__(self, seen: list[str]):
        self.seen = seen

    def on_chat_model_start(self, serialized, messages, **kwargs):
        self.seen.append("\n".join(m.content for m in messages[0]))
