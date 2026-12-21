"""Query rewriting: RRF fusion and the retriever with a fake LLM."""

import pytest
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.documents import Document
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.retrievers import BaseRetriever
from langchain_core.runnables import RunnableLambda
from openai import OpenAIError
from pydantic import Field

from rag.eval import GoldItem, evaluate
from rag.generation import build_chain
from rag.models import Reference
from rag.rewriting import RewritingRetriever, rrf_fuse


def _doc(name: str) -> Document:
    return Document(
        id=name,
        page_content=f"Treść {name}",
        metadata={"reference": Reference(f"{name}.md").to_dict(), "score": 0.5},
    )


A, B, C, D = (_doc(name) for name in "ABCD")


class DictRetriever(BaseRetriever):
    """Returns fixed documents per query and records the queries it got."""

    results: dict[str, list[Document]]
    seen: list[str] = Field(default_factory=list)

    def _get_relevant_documents(self, query, *, run_manager):
        self.seen.append(query)
        return self.results.get(query, [])


class FakeChatModel(FakeListChatModel):
    """Fake chat model; structured output turns each response line into one query."""

    def with_structured_output(self, schema, **kwargs):
        return self | RunnableLambda(lambda message: schema(queries=message.content.splitlines()))


class BrokenChatModel(FakeChatModel):
    """A chat model whose endpoint is down."""

    def _call(self, *args, **kwargs):
        raise OpenAIError("connection refused")


class InvalidOutputChatModel(FakeChatModel):
    """A chat model whose output does not fit the schema."""

    def with_structured_output(self, schema, **kwargs):
        def fail(_):
            raise OutputParserException("not a valid RewrittenQueries")

        return self | RunnableLambda(fail)


class _Recorder(BaseCallbackHandler):
    def __init__(self, seen: list[str]):
        self.seen = seen

    def on_chat_model_start(self, serialized, messages, **kwargs):
        self.seen.append("\n".join(m.content for m in messages[0]))


# --------------------------------------------------------------------------------- rrf_fuse


def test_rrf_fuse_prefers_parents_found_by_several_queries():
    fused = rrf_fuse([[A, B], [C, B]], ["q1", "q2"], k=3)
    assert [doc.id for doc in fused] == ["B", "A", "C"]
    assert fused[0].metadata["score"] == 1 / 62 + 1 / 62


def test_rrf_fuse_breaks_ties_by_the_first_query_and_limits_to_k():
    fused = rrf_fuse([[A], [C], [D]], ["q1", "q2", "q3"], k=2)
    assert [doc.id for doc in fused] == ["A", "C"]


def test_rrf_fuse_keeps_metadata_of_the_best_rank():
    fused = rrf_fuse([[A, B], [B]], ["pytanie", "podzapytanie"], k=2)
    b = next(doc for doc in fused if doc.id == "B")
    assert b.metadata["matched_query"] == "podzapytanie"
    assert b.metadata["reference"] == B.metadata["reference"]
    assert B.metadata["score"] == 0.5  # the input is not modified


# ------------------------------------------------------------------------ RewritingRetriever


def test_retriever_searches_question_and_rewritten_queries():
    base = DictRetriever(results={"Pytanie?": [A], "wagi przedmiotów": [B], "próg": [C]}, seen=[])
    llm = FakeChatModel(responses=["wagi przedmiotów\npróg\nPytanie?"])
    retriever = RewritingRetriever(base=base, llm=llm, n_queries=3, k=5)

    documents = retriever.invoke("Pytanie?")

    assert base.seen == ["Pytanie?", "wagi przedmiotów", "próg"]  # the question once, first
    assert [doc.id for doc in documents] == ["A", "B", "C"]


def test_retriever_falls_back_to_the_question_when_the_llm_fails():
    base = DictRetriever(results={"Pytanie?": [A]}, seen=[])
    retriever = RewritingRetriever(base=base, llm=BrokenChatModel(responses=[""]), n_queries=3)

    assert [doc.id for doc in retriever.invoke("Pytanie?")] == ["A"]
    assert base.seen == ["Pytanie?"]


def test_retriever_falls_back_to_the_question_when_the_output_is_invalid():
    base = DictRetriever(results={"Pytanie?": [A]})
    retriever = RewritingRetriever(
        base=base, llm=InvalidOutputChatModel(responses=[""]), n_queries=3
    )

    assert [doc.id for doc in retriever.invoke("Pytanie?")] == ["A"]
    assert base.seen == ["Pytanie?"]


def test_strict_retriever_raises_when_the_output_is_invalid():
    retriever = RewritingRetriever(
        base=DictRetriever(results={}),
        llm=InvalidOutputChatModel(responses=[""]),
        n_queries=3,
        strict=True,
    )

    with pytest.raises(OutputParserException):
        retriever.invoke("Pytanie?")


def test_strict_retriever_raises_when_the_llm_fails():
    base = DictRetriever(results={"Pytanie?": [A]})
    llm = BrokenChatModel(responses=[""])
    retriever = RewritingRetriever(base=base, llm=llm, n_queries=3, strict=True)

    with pytest.raises(OpenAIError):
        retriever.invoke("Pytanie?")
    assert base.seen == []  # nothing searched, so no baseline result under the rewriting label


def test_evaluate_reports_a_failed_rewrite_as_an_error(tokenizer):
    base = DictRetriever(results={"Pytanie?": [A]})
    llm = BrokenChatModel(responses=[""])
    retriever = RewritingRetriever(base=base, llm=llm, n_queries=3, strict=True)
    item = GoldItem(id="q1", question="Pytanie?", answer="-", source_ids=[])

    answerer = build_chain(retriever, llm).invoke
    results = evaluate([item], {}, retriever, tokenizer, top_k=5, answerer=answerer)

    assert "error" in results["rows"][0]
    assert "retrieved" not in results["rows"][0]
    assert results["summary"]["errors"] == 1


def test_rewrite_prompt_contains_the_question_and_the_limit():
    seen: list[str] = []
    llm = FakeChatModel(responses=["wagi"])
    retriever = RewritingRetriever(base=DictRetriever(results={}, seen=[]), llm=llm, n_queries=4)

    retriever.queries("Ile punktów?", callbacks=[_Recorder(seen)])

    assert "co najwyżej 4 krótkich zapytań" in seen[0]
    assert "Pytanie: Ile punktów?" in seen[0]


def test_chain_answers_the_original_question():
    base = DictRetriever(results={"Pytanie?": [A], "przepisane": [B]}, seen=[])
    llm = FakeChatModel(responses=["przepisane", "Odpowiedź [2]."])
    seen: list[str] = []
    chain = build_chain(RewritingRetriever(base=base, llm=llm, n_queries=1), llm)

    result = chain.invoke("Pytanie?", config={"callbacks": [_Recorder(seen)]})

    answer_prompt = seen[-1]
    assert "Pytanie: Pytanie?" in answer_prompt
    assert "Pytanie: przepisane" not in answer_prompt
    assert result.question == "Pytanie?"
    assert [doc.id for doc in result.documents] == ["A", "B"]
    assert result.citations == [2]
