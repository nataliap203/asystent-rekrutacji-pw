"""Tool `oblicz_punkty`: results to PK, error messages and numbered sources."""

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.retrievers import BaseRetriever
from qdrant_client import QdrantClient

from rag.agent import build_agent
from rag.models import Parent, Reference
from rag.store import fetch_parents_by_ids, upsert_parents
from rag.tools.oblicz_punkty import build_points_tool, rules_pages

PDF = "Studia stacjonarne I stopnia oraz jednolite studia magisterskie 2026_2027.pdf"
PARENTS = "docs_parents"


class NoRetriever(BaseRetriever):
    def _get_relevant_documents(self, query, *, run_manager):
        return []


class ToolChatModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


@pytest.fixture
def client() -> QdrantClient:
    client = QdrantClient(location=":memory:")
    client.create_collection(PARENTS, vectors_config={})
    pages = {17: "Wzór na PK.", 18: "Przeliczanie ocen.", 20: "Tabela wag."}
    upsert_parents(
        client,
        PARENTS,
        [Parent(Reference(PDF, pages=(n,)), n, text) for n, text in pages.items()],
    )
    return client


def _call(args: dict) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": "oblicz_punkty", "args": args, "id": "1"}])


def _run(settings, client, args: dict):
    llm = ToolChatModel(messages=iter([_call(args), AIMessage(content="PK wyliczone [1].")]))
    agent = build_agent(
        settings, NoRetriever(), llm, extra_tools=[build_points_tool(client, PARENTS)]
    )
    state = agent.invoke({"messages": ["Ile mam punktów?"]}, {"recursion_limit": 10})
    return state["documents"], state["messages"][2].content


ELEKTRONIKA = {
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


def test_fetch_parents_by_ids_finds_pages(client):
    found = fetch_parents_by_ids(client, PARENTS, [f"{PDF}#p17", f"{PDF}#p20", f"{PDF}#p99"])

    assert sorted(d.page_content for d in found) == ["Tabela wag.", "Wzór na PK."]


def test_rules_pages_has_formula_and_system_pages():
    assert rules_pages("stacjonarne", "matura")[0].endswith("#p17")


def test_points_are_computed_and_sources_are_numbered(settings, client):
    documents, text = _run(settings, client, ELEKTRONIKA)

    # 80*1.00 + 60*1.00 + (70*0.5)*0.25
    assert "PK = 148,75" in text.replace(".", ",")
    assert [d.page_content for d in documents] == ["Wzór na PK.", "Tabela wag."]
    assert "[1] (" in text and "[2] (" in text
    # The model gets only the labels to cite; the page text stays in the state.
    assert "Wzór na PK." not in text and "Tabela wag." not in text


def test_missing_subject_is_reported_to_the_model(settings, client):
    args = {**ELEKTRONIKA, "przedmioty": [{"kod": "MAT", "wynik": 80}]}

    documents, text = _run(settings, client, args)

    assert text.startswith("Błąd: Brak wyniku z języka obcego")
    assert documents == []


def test_ambiguous_major_lists_options(settings, client):
    args = {**ELEKTRONIKA, "kierunek": "Budownictwo", "forma": None, "miejsce": None}

    _, text = _run(settings, client, args)

    assert "niejednoznaczny" in text and "Płock" in text


def test_competition_gives_100_points_without_a_result(settings, client):
    przedmioty = [{"kod": "MAT", "wynik": 80}, {"kod": "FIZ"}, ELEKTRONIKA["przedmioty"][2]]
    args = {**ELEKTRONIKA, "przedmioty": przedmioty, "konkurs": ["FIZ"]}

    _, text = _run(settings, client, args)

    # 80*1.00 + 100*1.00 + (70*0.5)*0.25
    assert "PK = 188,75" in text.replace(".", ",")
    assert "FIZ" in text.split("Jako przedmiot do wyboru liczy się:")[1].split("\n")[0]


def test_competition_overrides_a_given_result(settings, client):
    args = {**ELEKTRONIKA, "konkurs": ["FIZ"]}  # FIZ = 60 is given, the competition wins

    _, text = _run(settings, client, args)

    assert "PK = 188,75" in text.replace(".", ",")


def test_competition_in_a_subject_without_weight_changes_nothing(settings, client):
    args = {**ELEKTRONIKA, "konkurs": ["HIS"]}  # Elektronika has no weight for HIS

    _, text = _run(settings, client, args)

    assert "PK = 148,75" in text.replace(".", ",")
    assert "(pominięte): HIS" in text


def test_unknown_competition_subject_is_an_error(settings, client):
    args = {**ELEKTRONIKA, "konkurs": ["XYZ"]}

    documents, text = _run(settings, client, args)

    # The schema rejects the code before the tool runs; the model gets the list of valid codes.
    assert text.startswith("Error invoking tool 'oblicz_punkty'")
    assert "'MAT', 'FIZ'" in text
    assert documents == []


def test_diploma_rules_are_a_source_even_when_the_diploma_loses(settings, client):
    upsert_parents(client, PARENTS, [Parent(Reference(PDF, pages=(19,)), 19, "Zasady technika.")])
    args = {**ELEKTRONIKA, "technik": {"zawod": "Technik elektronik", "wyniki": [10]}}

    documents, text = _run(settings, client, args)

    assert "Zasady technika." in [d.page_content for d in documents]
    assert "technik:" not in text.split("Jako przedmiot do wyboru liczy się:")[1].split("\n")[0]
