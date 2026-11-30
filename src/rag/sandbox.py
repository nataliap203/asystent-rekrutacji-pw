"""Eksperyment: retrieval w układzie "mały fragment do wyszukiwania, cała strona do LLM-a".

1. MinerU parsuje PDF, a `build_render_plan` daje listę `PlannedBlock` dla każdej strony.
2. Bloki każdej strony renderujemy do Markdowna i scalamy w jeden tekst.
3. Stronę tniemy na chunki po `CHUNK_TOKENS` tokenów z zakładką `OVERLAP_TOKENS`.
4. Chunki z embeddingami trafiają do `QdrantVectorStore`, a całe strony do osobnej
   kolekcji bez wektorów.
5. `PageRetriever` szuka po chunkach, grupuje trafienia po stronie i zwraca całe strony.

Użycie: `python -m rag.sandbox` albo `python -m rag.sandbox "pytanie 1" "pytanie 2"`.

Uwaga: planner scala bloki (np. tabele) ciągnące się przez kilka stron w bloku na pierwszej z nich.
Taka "strona" obejmuje więc kilka stron PDF-a, a kolejne mogą zostać puste.
"""

import sys
import uuid
from dataclasses import dataclass
from pathlib import Path

from docvortex.options import LatexDelimitersConfig
from docvortex.render._internal.common.planner import PlannedBlock, SourceNode, build_render_plan
from docvortex.render._internal.markdown.blocks import render_planned_block
from docvortex.schema import PAGE_AUXILIARY_BLOCK_TYPES
from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from langchain_openai import OpenAIEmbeddings
from langchain_qdrant import QdrantVectorStore
from mineru.parser import parse
from mineru.render import RenderMode
from qdrant_client import QdrantClient, models
from tokenizers import Tokenizer

from rag.config import Settings, get_settings
from rag.embeddings import format_query

PDF_PATH = (
    Path(__file__).parents[2]
    / "data"
    / "raw"
    / "Studia stacjonarne I stopnia oraz jednolite studia magisterskie 2026_2027.pdf"
)

# Tokenizer tego samego modelu, który liczy embeddingi (EMBED_MODEL=qwen3-embedding:0.6b).
TOKENIZER_NAME = "Qwen/Qwen3-Embedding-0.6B"
CHUNK_TOKENS = 512
OVERLAP_TOKENS = 75

# ":memory:" nie wymaga Dockera, ale indeks znika po zakończeniu programu.
# Dla serwera z docker-compose: "http://localhost:6333".
QDRANT_URL = ":memory:"
CHUNKS_COLLECTION = "sandbox_chunks"
PAGES_COLLECTION = "sandbox_pages"

DEFAULT_QUERIES = [
    "Jakie punkty można dostać za dyplom technika na kierunku Automatyka i Robotyka?",
    "Jak obliczane są punkty kwalifikacyjne?",
]


@dataclass
class Page:
    """Wyrenderowana strona: to ona trafia do kontekstu LLM-a."""

    source: str  # nazwa pliku PDF
    number: int  # numer strony PDF-a (od 1), na której zaczyna się treść
    source_pages: list[int]  # wszystkie strony PDF-a, z których pochodzi treść
    markdown: str

    @property
    def id(self) -> str:
        """Deterministyczne id, unikalne także między plikami PDF."""
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{self.source}|{self.number}"))

    @property
    def metadata(self) -> dict:
        return {
            "page_id": self.id,
            "source": self.source,
            "page": self.number,
            "source_pages": self.source_pages,
        }


# --- Parsowanie i chunking ---------------------------------------------------------------


def source_page_numbers(node: SourceNode) -> set[int]:
    """Numery stron (od 1) zebrane z całego drzewa źródeł bloku, także po scaleniu."""
    numbers = {ref.page_idx + 1 for ref in node.refs}
    for child in node.children:
        numbers |= source_page_numbers(child)
    return numbers


def render_page(source: str, number: int, blocks: list[PlannedBlock]) -> Page | None:
    """Scala bloki strony w jeden Markdown. Zwraca None, jeśli strona nie ma treści."""
    parts: list[str] = []
    source_pages = {number}
    for block in blocks:
        if block.removed or block.block.type in PAGE_AUXILIARY_BLOCK_TYPES:
            continue
        text = render_planned_block(block, delimiters=LatexDelimitersConfig(), asset_base_url="")
        if not text or not text.strip():
            continue
        parts.append(text.strip("\n"))
        if block.sources is not None:
            source_pages |= source_page_numbers(block.sources)

    if not parts:
        return None
    return Page(source, number, sorted(source_pages), "\n\n".join(parts))


def render_pages(pdf_path: Path) -> list[Page]:
    result = parse(pdf_path, tier="standard")
    plan = build_render_plan(result.middle_json, include_source_map=True, mode=RenderMode.DEFAULT)
    pages = (
        render_page(pdf_path.name, number, blocks) for number, blocks in enumerate(plan, start=1)
    )
    return [page for page in pages if page is not None]


def chunk_page(page: Page, tokenizer: Tokenizer, size: int, overlap: int) -> list[Document]:
    """Okno przesuwne po tokenach. Chunki nie przekraczają granicy strony."""
    if not 0 <= overlap < size:
        raise ValueError("Wymagane 0 <= overlap < size")

    # offsets[i] = (początek, koniec) i-tego tokena w oryginalnym tekście. Tniemy oryginał,
    # zamiast dekodować tokeny, więc chunk jest dokładnym wycinkiem strony.
    offsets = tokenizer.encode(page.markdown, add_special_tokens=False).offsets

    chunks: list[Document] = []
    for start in range(0, len(offsets), size - overlap):
        window = offsets[start : start + size]
        chunk_index = len(chunks)
        chunks.append(
            Document(
                id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{page.id}|{chunk_index}")),
                page_content=page.markdown[window[0][0] : window[-1][1]],
                metadata={**page.metadata, "chunk_index": chunk_index},
            )
        )
        if start + size >= len(offsets):  # reszta byłaby w całości zawarta w zakładce
            break
    return chunks


# --- Embeddingi i indeks -----------------------------------------------------------------


class InstructedEmbeddings(OpenAIEmbeddings):
    """Instrukcję dostaje tylko zapytanie, dokumenty nie (patrz `rag.embeddings`)."""

    query_instruction: str = ""

    def embed_query(self, text: str, **kwargs) -> list[float]:
        return super().embed_query(format_query(text, self.query_instruction), **kwargs)


def build_embeddings(settings: Settings) -> InstructedEmbeddings:
    return InstructedEmbeddings(
        model=settings.embed_model,
        base_url=settings.embed_base_url,
        api_key=settings.embed_api_key,
        query_instruction=settings.embed_query_instruction,
        check_embedding_ctx_length=False,  # wysyłaj tekst, nie tokeny (API Ollamy)
        chunk_size=32,  # liczba tekstów w jednym żądaniu
    )


def recreate_collections(client: QdrantClient, dim: int) -> None:
    for name in (CHUNKS_COLLECTION, PAGES_COLLECTION):
        if client.collection_exists(name):
            client.delete_collection(name)
    client.create_collection(
        CHUNKS_COLLECTION,
        vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE),
    )
    # Strony pobieramy tylko po id, więc ta kolekcja nie ma wektorów.
    client.create_collection(PAGES_COLLECTION, vectors_config={})


def index_pages(
    client: QdrantClient,
    embeddings: InstructedEmbeddings,
    pages: list[Page],
    chunks: list[Document],
) -> QdrantVectorStore:
    recreate_collections(client, dim=len(embeddings.embed_documents(["wymiar"])[0]))

    # Układ payloadu jak w chunkach: `page_content` + `metadata`.
    client.upsert(
        PAGES_COLLECTION,
        points=[
            models.PointStruct(
                id=page.id,
                vector={},
                payload={"page_content": page.markdown, "metadata": page.metadata},
            )
            for page in pages
        ],
    )

    vector_store = QdrantVectorStore(
        client=client, collection_name=CHUNKS_COLLECTION, embedding=embeddings
    )
    vector_store.add_documents(chunks, ids=[chunk.id for chunk in chunks])
    return vector_store


# --- Retrieval ---------------------------------------------------------------------------


class PageRetriever(BaseRetriever):
    """Szuka po chunkach, a zwraca do `k` różnych stron, od najlepiej dopasowanej."""

    vector_store: QdrantVectorStore
    pages_collection: str
    k: int = 5
    query_filter: models.Filter | None = None  # klucze w postaci "metadata.source"

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        store = self.vector_store
        if store.embeddings is None:
            raise RuntimeError("PageRetriever wymaga vector store z modelem embeddingów")
        result = store.client.query_points_groups(
            collection_name=store.collection_name,
            query=store.embeddings.embed_query(query),
            using=store.vector_name,
            query_filter=self.query_filter,
            group_by="metadata.page_id",
            limit=self.k,  # liczba stron
            group_size=1,  # tylko najlepszy chunk z każdej strony
            with_payload=True,
            with_lookup=models.WithLookup(
                collection=self.pages_collection, with_payload=True, with_vectors=False
            ),
        )

        documents: list[Document] = []
        for group in result.groups:
            if group.lookup is None or group.lookup.payload is None:
                raise RuntimeError(f"Brak strony {group.id} w {self.pages_collection!r}")
            best_chunk = group.hits[0]
            if best_chunk.payload is None:
                raise RuntimeError(f"Chunk {best_chunk.id} nie ma payloadu")
            page = group.lookup.payload
            documents.append(
                Document(
                    id=str(group.id),
                    page_content=page["page_content"],
                    metadata={
                        **page["metadata"],
                        "score": best_chunk.score,
                        "matched_chunk": best_chunk.payload["page_content"],
                        "matched_chunk_index": best_chunk.payload["metadata"]["chunk_index"],
                    },
                )
            )
        return documents


# --- Demo --------------------------------------------------------------------------------


def main() -> None:
    settings = get_settings()
    queries = sys.argv[1:] or DEFAULT_QUERIES

    tokenizer = Tokenizer.from_pretrained(TOKENIZER_NAME)
    pages = render_pages(PDF_PATH)
    chunks = [
        chunk
        for page in pages
        for chunk in chunk_page(page, tokenizer, CHUNK_TOKENS, OVERLAP_TOKENS)
    ]

    client = QdrantClient(location=QDRANT_URL)
    vector_store = index_pages(client, build_embeddings(settings), pages, chunks)
    print(f"\nZaindeksowano {len(pages)} stron i {len(chunks)} chunków")

    retriever = PageRetriever(
        vector_store=vector_store, pages_collection=PAGES_COLLECTION, k=settings.top_k
    )
    for query in queries:
        documents = retriever.invoke(query)
        print(f"\n=== {query}")
        for rank, document in enumerate(documents, start=1):
            meta = document.metadata
            tokens = len(tokenizer.encode(document.page_content, add_special_tokens=False).ids)
            snippet = " ".join(meta["matched_chunk"].split())[:160]
            print(
                f"{rank}. strona {meta['page']} (źródła {meta['source_pages']}), "
                f"score {meta['score']:.3f}, chunk {meta['matched_chunk_index']}, "
                f"{tokens} tokenów\n   {snippet}"
            )
        total = sum(
            len(tokenizer.encode(d.page_content, add_special_tokens=False).ids) for d in documents
        )
        print(f"Kontekst dla LLM-a: {total} tokenów")

    client.close()


if __name__ == "__main__":
    main()
