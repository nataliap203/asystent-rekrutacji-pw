"""Query rewriting: an LLM turns the user's question into search queries (multi-query).

Candidates ask in everyday language and often about several things at once (a formula, subject
weights and last year's threshold). One query rarely finds all the parents needed, so the
question is rewritten into up to `n` short queries in the vocabulary of the documents. Each query
is searched separately and the rankings are fused with Reciprocal Rank Fusion.

The original question is always the first query, so a poor rewrite can only add parents, not
lose the ones the plain search would find. Only retrieval changes: the answering model still
receives the original question.
"""

import logging
import re

from langchain_core.callbacks import CallbackManagerForRetrieverRun, Callbacks
from langchain_core.documents import Document
from langchain_core.language_models import BaseChatModel
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.retrievers import BaseRetriever
from openai import OpenAIError
from pydantic import Field

logger = logging.getLogger(__name__)

REWRITE_SYSTEM_PROMPT = """\
Przygotowujesz zapytania do wyszukiwarki dokumentów rekrutacyjnych Politechniki Warszawskiej \
(rok akademicki 2026/2027). Nie odpowiadasz na pytania.

Przepisz pytanie kandydata na co najwyżej {n} krótkich zapytań, po jednym w linii.
- Pytanie złożone rozbij na osobne zapytania, po jednym na każdą potrzebną informację \
(np. sposób liczenia punktów kwalifikacyjnych, wagi przedmiotów na kierunku, próg punktowy, \
terminy w harmonogramie rekrutacji, wymagane dokumenty).
- Używaj słownictwa z oficjalnych dokumentów zamiast potocznego („matematyka na poziomie \
rozszerzonym” zamiast „rozszerzona matma”).
- Zachowaj nazwy kierunków, wydziałów, stopień i formę studiów, jeśli występują w pytaniu. \
NIE dopisuj stopnia, formy studiów, kierunku ani wydziału, których w pytaniu nie ma.
- Nie podawaj wyników, liczb ani dat, których nie ma w pytaniu.
- Wypisz same zapytania: bez numeracji, komentarzy i wstępu.
"""

REWRITE_PROMPT = ChatPromptTemplate.from_messages(
    [("system", REWRITE_SYSTEM_PROMPT), ("human", "Pytanie: {question}")]
)

# Numbering and bullets that models add despite the instruction: "1.", "2)", "-", "*", "•".
_LIST_PREFIX = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s*")
_THINK = re.compile(r"<think>.*?</think>", flags=re.DOTALL)
_QUOTES = "\"'„”“`"


def parse_queries(text: str, n: int) -> list[str]:
    """Extracts search queries from the model output, one per line.

    Args:
        text: Model output.
        n: Maximum number of queries.

    Returns:
        Up to `n` distinct queries (case ignored) without list markers or quotes, in order.
        Lines ending with a colon are taken for a preamble ("Zapytania:") and skipped.
    """
    queries: dict[str, str] = {}
    for line in _THINK.sub("", text).splitlines():
        query = _LIST_PREFIX.sub("", line).strip().strip(_QUOTES).strip()
        if query and not query.endswith(":"):
            queries.setdefault(query.casefold(), query)
    return list(queries.values())[:n]


def rrf_fuse(
    rankings: list[list[Document]], queries: list[str], k: int, c: int = 60
) -> list[Document]:
    """Fuses rankings of parents with Reciprocal Rank Fusion.

    A parent scores the sum of `1 / (c + rank)` over the rankings that contain it. Ties keep the
    order of first appearance, so the ranking of the original question wins them.

    Args:
        rankings: One ranking per query, best first; parents are matched by `Document.id`.
        queries: The query behind each ranking.
        k: Maximum number of parents returned.
        c: RRF constant; larger values flatten the differences between ranks.

    Returns:
        Up to `k` parents. Metadata is taken from the parent's best rank and gets `score` (the
        fused score) and `matched_query` (the query that ranked it best).
    """
    scores: dict[str, float] = {}
    best: dict[str, tuple[int, Document, str]] = {}
    for ranking, query in zip(rankings, queries, strict=True):
        for rank, doc in enumerate(ranking, start=1):
            key = doc.id or doc.page_content
            scores[key] = scores.get(key, 0.0) + 1 / (c + rank)
            if key not in best or rank < best[key][0]:
                best[key] = (rank, doc, query)
    top = sorted(scores, key=lambda key: -scores[key])[:k]  # stable: ties keep first appearance
    return [
        Document(
            id=best[key][1].id,
            page_content=best[key][1].page_content,
            metadata={**best[key][1].metadata, "score": scores[key], "matched_query": best[key][2]},
        )
        for key in top
    ]


class RewritingRetriever(BaseRetriever):
    """Rewrites the question into several queries, searches each and fuses the results.

    Attributes:
        base: Retriever for a single query (e.g. `ParentRetriever`).
        llm: Chat model that writes the queries.
        n_queries: Maximum number of queries written by the model (the original is extra).
        k: Maximum number of parents after fusion; set it to the `k` of `base`.
        strict: Raise when the model call fails instead of searching the question only. Use it
            in evaluation, where a silent fallback would report baseline results as rewriting.
    """

    base: BaseRetriever
    llm: BaseChatModel
    n_queries: int = Field(3, gt=0)
    k: int = Field(5, gt=0)
    strict: bool = False

    def queries(self, question: str, callbacks: Callbacks = None) -> list[str]:
        """Writes the search queries for a question.

        Args:
            question: The user's question.
            callbacks: LangChain callbacks passed to the model call.

        Returns:
            The question followed by the distinct rewritten queries. Unless `strict`, only the
            question if the model call fails, so a broken rewrite does not stop answering.

        Raises:
            OpenAIError: If the model call fails and `strict` is set.
        """
        chain = REWRITE_PROMPT | self.llm | StrOutputParser()
        try:
            text = chain.invoke(
                {"question": question, "n": self.n_queries}, config={"callbacks": callbacks}
            )
        except OpenAIError as err:
            if self.strict:
                raise
            logger.warning("Query rewriting failed, searching the question only: %s", err)
            return [question]
        rewritten = [
            q for q in parse_queries(text, self.n_queries) if q.casefold() != question.casefold()
        ]
        logger.info("Rewritten queries for %r: %s", question, rewritten)
        return [question, *rewritten]

    def search(self, queries: list[str], callbacks: Callbacks = None) -> list[Document]:
        """Searches every query with `base` and fuses the rankings.

        Args:
            queries: Queries, the original question first.
            callbacks: LangChain callbacks passed to the searches.

        Returns:
            Up to `k` parents, see `rrf_fuse`.
        """
        rankings = [self.base.invoke(q, config={"callbacks": callbacks}) for q in queries]
        return rrf_fuse(rankings, queries, self.k)

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        """Rewrites the question, then searches and fuses.

        Args:
            query: The user's question.
            run_manager: LangChain callback manager; its children trace the model and searches.

        Returns:
            Up to `k` parents, see `rrf_fuse`.
        """
        callbacks = run_manager.get_child()
        return self.search(self.queries(query, callbacks), callbacks)
