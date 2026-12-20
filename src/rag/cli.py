"""Command-line interface: `uv run rag <command>` (the Makefile only wraps it)."""

import argparse
import logging
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from dotenv import load_dotenv
from rich.console import Console
from rich.logging import RichHandler
from rich.markup import escape

from rag.config import get_settings

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel
    from langchain_core.retrievers import BaseRetriever

    from rag.config import Settings
    from rag.generation import RagAnswer
    from rag.retrieval import ParentRetriever

console = Console()
SEARCH_MODES = ("dense", "hybrid")
REWRITE_HELP = (
    "query rewriting: ile zapytań LLM pisze z pytania, 0 = wyłączone (domyślnie REWRITE_QUERIES)"
)


def cmd_ingest(args: argparse.Namespace) -> None:
    """Runs `rag ingest` and prints a summary.

    Args:
        args: Parsed arguments: `paths`, `collection`, `recreate`, `prune`.

    Raises:
        RuntimeError: If `QDRANT_URL` is `:memory:` or ingest fails.
    """
    from rag.ingestion.pipeline import ingest

    settings = get_settings()
    if settings.qdrant_url == ":memory:":
        raise RuntimeError("QDRANT_URL=:memory: nie utworzy trwałej bazy")

    stats = ingest(
        [Path(p) for p in (args.paths or [settings.data_dir])],
        settings,
        collection=args.collection,
        recreate=args.recreate,
        prune=args.prune,
    )
    console.print(
        f"✅ Zaindeksowano {stats['chunks']} chunków i {stats['parents']} rodziców "
        f"z {stats['files']} plików do kolekcji [bold]{stats['collection']}[/] "
        f"w {stats['total_s']}s (embedding: {stats['embed_s']}s)"
    )


def build_retriever(args: argparse.Namespace) -> ParentRetriever:
    """Creates the retriever from the settings and the command-line overrides.

    Args:
        args: Parsed arguments of `search` or `ask`.

    Returns:
        A configured `ParentRetriever`.

    Raises:
        RuntimeError: If the chunk collection does not exist.
    """
    from qdrant_client import models

    from rag.embeddings import build_embeddings
    from rag.retrieval import ParentRetriever
    from rag.store import collection_names, get_client, match

    settings = get_settings()
    chunks_name, parents_name = collection_names(args.collection or settings.collection)
    client = get_client(settings.qdrant_url)
    if not client.collection_exists(chunks_name):
        raise RuntimeError(f"Brak kolekcji {chunks_name!r}. Uruchom najpierw: make ingest")

    config = retrieval_config(args)
    reranker = None
    if config["rerank"]:
        from rag.rerank import build_cross_encoder

        reranker = build_cross_encoder(
            settings.rerank_model, settings.rerank_max_length, settings.rerank_batch_size
        )
    return ParentRetriever(
        client=client,
        embeddings=build_embeddings(settings),
        chunks_collection=chunks_name,
        parents_collection=parents_name,
        k=config["top_k"],
        search_mode=config["search_mode"],
        prefetch_limit=config["prefetch_limit"],
        reranker=reranker,
        rerank_candidates=config["rerank_candidates"],
        rerank_input=config["rerank_input"],
        rerank_chunks_per_parent=config["rerank_chunks_per_parent"],
        query_filter=models.Filter(must=[match("metadata.source", args.source)])
        if args.source
        else None,
    )


def retrieval_config(args: argparse.Namespace) -> dict[str, Any]:
    """Merges the retrieval settings from `.env` with the command-line overrides.

    Args:
        args: Parsed arguments of `search`, `ask` or `eval`; a None flag keeps the setting.

    Returns:
        Effective retrieval and rerank settings, keyed like the `Settings` fields.
    """
    settings = get_settings()
    overrides = {
        "top_k": args.k,
        "search_mode": args.mode,
        "prefetch_limit": args.prefetch_limit,
        "rerank": args.rerank,
        "rerank_candidates": args.rerank_candidates,
        "rerank_input": args.rerank_input,
        "rerank_chunks_per_parent": args.rerank_chunks_per_parent,
    }
    config = {
        name: getattr(settings, name) if value is None else value
        for name, value in overrides.items()
    }
    config |= {
        "rerank_model": settings.rerank_model,
        "rerank_max_length": settings.rerank_max_length,
    }
    return config


def add_retrieval_args(parser: argparse.ArgumentParser) -> None:
    """Adds the retrieval options shared by `search`, `ask` and `eval`.

    Args:
        parser: Subcommand parser to extend.
    """
    parser.add_argument("-k", type=int, help="liczba rodziców (domyślnie TOP_K)")
    parser.add_argument("--collection", help="nazwa kolekcji (domyślnie COLLECTION)")
    parser.add_argument(
        "--mode", choices=SEARCH_MODES, help="tryb wyszukiwania (domyślnie SEARCH_MODE)"
    )
    parser.add_argument(
        "--prefetch-limit", type=int, help="chunki z dense i BM25 przed fuzją (PREFETCH_LIMIT)"
    )
    parser.add_argument(
        "--rerank",
        action=argparse.BooleanOptionalAction,
        help="reranking cross-encoderem (domyślnie RERANK)",
    )
    parser.add_argument(
        "--rerank-candidates", type=int, help="rodzice oceniani przez reranker (RERANK_CANDIDATES)"
    )
    parser.add_argument(
        "--rerank-input",
        choices=("parent", "chunk"),
        help="co ocenia reranker: najlepsze chunki rodzica lub cały rodzic (RERANK_INPUT)",
    )
    parser.add_argument(
        "--rerank-chunks-per-parent",
        type=int,
        help="ile chunków każdego rodzica ocenia reranker (RERANK_CHUNKS_PER_PARENT)",
    )
    parser.add_argument("--rewrite", type=int, metavar="N", help=REWRITE_HELP)


def rewrite_count(args: argparse.Namespace) -> int:
    """Number of rewritten queries: the `rewrite` arg, or `REWRITE_QUERIES` if not given.

    Args:
        args: Parsed arguments of `search`, `ask` or `eval`.

    Returns:
        0 if query rewriting is off.
    """
    return get_settings().rewrite_queries if args.rewrite is None else args.rewrite


def with_rewriting(
    retriever: ParentRetriever, llm: BaseChatModel, n: int, *, strict: bool = False
) -> BaseRetriever:
    """Wraps the retriever in query rewriting, unless `n` is 0.

    Args:
        retriever: Retriever for a single query.
        llm: Chat model that writes the queries.
        n: Maximum number of rewritten queries.
        strict: A failed rewrite raises instead of searching the question only (evaluation).

    Returns:
        A `RewritingRetriever` returning as many parents as `retriever`, or `retriever` itself.
    """
    from rag.rewriting import RewritingRetriever

    if n == 0:
        return retriever
    return RewritingRetriever(base=retriever, llm=llm, n_queries=n, k=retriever.k, strict=strict)


def cmd_search(args: argparse.Namespace) -> None:
    """Runs `rag search`: prints the retrieved parents for each question.

    With query rewriting the queries written by the LLM are printed first.

    Args:
        args: Parsed arguments: `questions`, `k`, `collection`, `source`, `mode`, `rewrite`,
            `show_context`.
    """
    from rag.generation import build_llm
    from rag.models import Reference
    from rag.rewriting import RewritingRetriever
    from rag.tokens import count_tokens, load_tokenizer

    settings = get_settings()
    retriever = build_retriever(args)
    n_rewrite = rewrite_count(args)
    if n_rewrite:
        retriever = with_rewriting(retriever, build_llm(settings), n_rewrite)
    tokenizer = load_tokenizer(settings.chunking.tokenizer)
    for question in args.questions:
        console.rule(escape(question))
        if isinstance(retriever, RewritingRetriever):
            queries = retriever.queries(question)
            console.print("[bold]Zapytania:[/]")
            for query in queries:
                console.print(escape(f"  • {query}"), highlight=False)
            documents = retriever.search(queries)
        else:
            documents = retriever.invoke(question)
        for rank, document in enumerate(documents, start=1):
            meta = document.metadata
            ref = Reference.from_dict(meta["reference"])
            tokens = count_tokens(document.page_content, tokenizer)
            # escape: „[1]” i fragmenty dokumentów rich wziąłby za znaczniki formatowania.
            console.print(
                escape(f"[{rank}] {ref.label}  ")
                + f"[dim](score {meta['score']:.3f}, chunk {meta['matched_chunk_index']}, "
                f"{tokens} tokenów)[/]",
                highlight=False,
            )
            if "matched_query" in meta:
                console.print(escape(f"    zapytanie: {meta['matched_query']}"), style="dim")
            console.print(escape(f"    {' '.join(meta['matched_chunk'].split())[:160]}"))
            if args.show_context:
                console.print(escape(document.page_content))
        total = sum(count_tokens(d.page_content, tokenizer) for d in documents)
        console.print(f"[dim]Kontekst dla LLM-a: {total} tokenów[/]")


def cmd_ask(args: argparse.Namespace) -> None:
    """Runs `rag ask`: answers each question from the retrieved context, with citations.

    Args:
        args: Parsed arguments: `questions`, `k`, `collection`, `source`, `mode`, `rewrite`,
            `show_sources`.
    """
    from rag.generation import build_llm
    from rag.models import Reference

    settings = get_settings()
    llm = build_llm(settings)
    base = build_retriever(args)
    retriever = with_rewriting(base, llm, rewrite_count(args))
    answerer = build_answerer(settings, retriever, llm, agent=args.agent, base=base)
    for question in args.questions:
        result = answerer(question)
        console.rule(escape(question))
        console.print(escape(result.answer), highlight=False)
        console.print()
        if result.answered_from_context:
            console.print("[bold]Źródła:[/]")
            for number, ref in result.cited_references:
                console.print(escape(f"  [{number}] {ref.label}"), highlight=False)
        else:
            console.print("[dim]Odpowiedź bez cytatów (brak informacji w kontekście).[/]")
        if args.show_sources:
            cited = set(result.citations)
            console.print("[dim]Pobrane przez retrieval:[/]")
            for number, doc in enumerate(result.documents, start=1):
                label = Reference.from_dict(doc.metadata["reference"]).label
                mark = "✓" if number in cited else " "
                console.print(
                    escape(f"  {mark} [{number}] {label}")
                    + f"  [dim](score {doc.metadata['score']:.3f})[/]",
                    highlight=False,
                )


def build_answerer(
    settings: Settings,
    retriever: BaseRetriever,
    llm: BaseChatModel,
    agent: bool,
    base: ParentRetriever | None = None,
) -> Callable[[str], RagAnswer]:
    """Builds the plain RAG chain, or the agent.

    Args:
        settings: Application settings.
        retriever: Retriever of parents, possibly wrapped (e.g. with query rewriting).
        llm: Chat model.
        agent: Build the agent (no memory between questions) instead of the chain.
        base: The `ParentRetriever` under `retriever`; the agent takes the Qdrant client and the
            parents collection for `oblicz_punkty` and `sprawdz_prog` from it.

    Returns:
        A function taking the question and returning a `RagAnswer`.
    """
    if agent:
        from rag.agent import answer, build_agent

        graph = build_agent(
            settings,
            retriever,
            llm,
            client=base.client if base else None,
            parents_collection=base.parents_collection if base else None,
        )
        return lambda question: answer(graph, settings, question)
    from rag.generation import build_chain

    return build_chain(retriever, llm).invoke


def cmd_eval(args: argparse.Namespace) -> None:
    """Runs `rag eval`: computes the metrics on the golden set, prints and saves them.

    Args:
        args: Parsed arguments: `golden`, `generate`, `k`, `collection`, `mode`, `rewrite`,
            `source` (always None).

    Raises:
        RuntimeError: If the LLM failed on every question.
    """
    from rich.progress import track
    from rich.table import Table

    from rag.eval import evaluate, load_golden, resolve_sources, save_results, summary_table
    from rag.generation import build_llm
    from rag.store import fetch_parents
    from rag.tokens import load_tokenizer

    settings = get_settings()
    golden = Path(args.golden)
    items = load_golden(golden)
    base = build_retriever(args)
    resolved = resolve_sources(items, fetch_parents(base.client, base.parents_collection))
    n_rewrite = rewrite_count(args)
    llm = build_llm(settings) if args.generate or n_rewrite else None
    # strict: a failed rewrite becomes an error row (or stops a retrieval-only run) instead of
    # silently measuring the question alone under the rewriting label.
    retriever = with_rewriting(base, llm, n_rewrite, strict=True) if llm is not None else base
    results = evaluate(
        track(items, description="Ewaluacja", console=console),
        resolved,
        retriever,
        load_tokenizer(settings.chunking.tokenizer),
        top_k=base.k,
        answerer=build_answerer(settings, retriever, llm, agent=args.agent, base=base)
        if args.generate and llm is not None
        else None,
    )

    errors = [row["error"] for row in results["rows"] if "error" in row]
    if len(errors) == len(items):
        raise RuntimeError(f"LLM nie odpowiedział na żadne pytanie. Pierwszy błąd: {errors[0]}")

    for title, group in (("expected", "by_expected"), ("kategoria", "by_category")):
        header, *body = summary_table(results, group)
        table = Table(title=f"Średnie: {title}")
        for i, name in enumerate(header):
            table.add_column(name, justify="right" if i else "left", no_wrap=True)
        for cells in body:
            table.add_row(*cells)
        console.print(table)
    if errors:
        console.print(
            f"[yellow]Błędy LLM-a: {len(errors)} z {len(items)} pytań[/] "
            "(nie wchodzą do średnich metryk odpowiedzi)"
        )

    collection = args.collection or settings.collection
    config = retrieval_config(args)
    label = (
        f"{golden.stem}_{collection}"
        + (f"_rw{n_rewrite}" if n_rewrite else "")
        + (f"_{settings.llm_model}" if args.generate else "")
        + ("_agent" if args.agent else "")
    )
    if config["rerank"]:
        label += f"_rerank-{config['rerank_input']}"
        if config["rerank_input"] == "chunk":
            label += str(config["rerank_chunks_per_parent"])
    run = {
        "golden": str(golden),
        "collection": collection,
        "rewrite_queries": n_rewrite,
        "generate": args.generate,
        "agent": args.agent,
        **config,
    }
    path = save_results(results, settings, Path("eval/results"), label, run)
    console.print(f"[dim]Zapisano: {path} (i raport .md)[/]")


def build_parser() -> argparse.ArgumentParser:
    """Builds the argument parser with all subcommands.

    Returns:
        The parser; each subcommand sets `func` to its handler.
    """
    parser = argparse.ArgumentParser(prog="rag", description="Asystent Rekrutacji PW")
    parser.add_argument("-v", "--verbose", action="store_true", help="więcej logów")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("ingest", help="zaindeksuj dokumenty")
    p.add_argument("paths", nargs="*", help="pliki lub katalogi (domyślnie DATA_DIR z .env)")
    p.add_argument("--collection", help="nazwa kolekcji (domyślnie COLLECTION z .env)")
    p.add_argument("--recreate", action="store_true", help="usuń i utwórz kolekcje od nowa")
    p.add_argument(
        "--prune",
        action="store_true",
        help="usuń z bazy dokumenty spoza podanych ścieżek (baza = lustro tych ścieżek)",
    )
    p.set_defaults(func=cmd_ingest)

    p = sub.add_parser("search", help="pokaż, co znajduje retrieval (bez generacji)")
    p.add_argument("questions", nargs="+")
    add_retrieval_args(p)
    p.add_argument("--source", help="szukaj tylko w pliku o tej nazwie")
    p.add_argument("--show-context", action="store_true", help="pokaż pełny tekst rodziców")
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("ask", help="odpowiedz na pytanie z cytatami (retrieval + LLM)")
    p.add_argument("questions", nargs="+")
    add_retrieval_args(p)
    p.add_argument("--source", help="szukaj tylko w pliku o tej nazwie")
    p.add_argument(
        "--show-sources", action="store_true", help="pokaż wszystkie pobrane źródła ze score"
    )
    p.add_argument("--agent", action="store_true", help="odpowiadaj agentem z narzędziami")
    p.set_defaults(func=cmd_ask)

    p = sub.add_parser("eval", help="policz metryki na golden secie")
    p.add_argument("--golden", default="eval/golden.jsonl", help="plik JSONL z pytaniami")
    p.add_argument("--generate", action="store_true", help="oceniaj też odpowiedzi LLM-a (wolniej)")
    p.add_argument("--agent", action="store_true", help="oceniaj agenta zamiast zwykłego łańcucha")
    add_retrieval_args(p)
    p.set_defaults(func=cmd_eval, source=None)
    return parser


def main(argv: list[str] | None = None) -> None:
    """Entry point of the `rag` command; errors exit with code 1.

    Args:
        argv: Command-line arguments; `sys.argv[1:]` if None.
    """
    # pydantic-settings reads `.env` without exporting it, but LangSmith (LANGSMITH_*) reads
    # only the environment. The shell still wins: existing variables are not overwritten.
    load_dotenv()
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(message)s",
        handlers=[RichHandler(show_path=False, show_time=False)],
    )
    # Postęp ingestu (jedna linia na plik) pokazujemy zawsze: parsowanie PDF-ów trwa.
    logging.getLogger("rag.ingestion").setLevel(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        args.func(args)
    except (RuntimeError, ValueError) as err:
        console.print(f"[red]Błąd:[/] {err}")
        sys.exit(1)


if __name__ == "__main__":
    main()
