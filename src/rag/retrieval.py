"""Retrieval: searches chunks, returns whole parents (PDF pages, MD sections, table blocks)."""

from typing import Any, Literal

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.retrievers import BaseRetriever
from qdrant_client import QdrantClient, models

from rag.bm25 import Lemmatizer, bm25_query, morfeusz_lemmatize
from rag.rerank import Reranker
from rag.store import DENSE, SPARSE


class ParentRetriever(BaseRetriever):
    """Searches chunks and returns up to `k` distinct parents, best match first.

    Attributes:
        client: Qdrant client.
        embeddings: Embedding model used for the query.
        chunks_collection: Collection with chunk vectors.
        parents_collection: Collection with parents.
        k: Maximum number of parents.
        query_filter: Optional filter on chunks, keys like `"metadata.source"`.
        search_mode: `"hybrid"` fuses dense and BM25 rankings with Reciprocal Rank Fusion;
            `"dense"` uses only the embeddings.
        prefetch_limit: Chunks taken from each search before fusion (hybrid only).
        lemmatize: Turns the query into BM25 terms; must match the one used at ingest.
        reranker: Optional cross-encoder; when set, `rerank_candidates` parents are retrieved,
            rescored and the best `k` returned.
        rerank_candidates: Parents retrieved before reranking.
        rerank_input: Text given to the reranker: the whole parent, or its best chunks
            (the parent then gets the highest chunk score).
        rerank_chunks_per_parent: Chunks of each parent scored when `rerank_input="chunk"`.
    """

    client: QdrantClient
    embeddings: Embeddings
    chunks_collection: str
    parents_collection: str
    k: int = 5
    query_filter: models.Filter | None = None
    search_mode: Literal["dense", "hybrid"] = "hybrid"
    prefetch_limit: int = 20
    lemmatize: Lemmatizer = morfeusz_lemmatize
    reranker: Reranker | None = None
    rerank_candidates: int = 20
    rerank_input: Literal["parent", "chunk"] = "chunk"
    rerank_chunks_per_parent: int = 3

    @property
    def _limit(self) -> int:
        """Number of parents taken from Qdrant (more than `k` when reranking)."""
        return max(self.rerank_candidates, self.k) if self.reranker else self.k

    @property
    def _group_size(self) -> int:
        """Chunks taken per parent: several only when the reranker scores chunks."""
        if self.reranker and self.rerank_input == "chunk":
            return self.rerank_chunks_per_parent
        return 1

    def _query(self, query: str) -> dict[str, Any]:
        """Builds the query arguments of `query_points_groups` for the search mode."""
        dense = self.embeddings.embed_query(query)
        sparse = bm25_query(query, self.lemmatize) if self.search_mode == "hybrid" else None
        if sparse is None or not sparse.indices:  # no terms (e.g. only punctuation): dense only
            return {"query": dense, "using": DENSE, "query_filter": self.query_filter}
        # Each search returns chunks, so several hits may share a parent; prefetching more than
        # the number of parents keeps enough distinct parents after grouping.
        limit = max(self.prefetch_limit, self._limit)
        return {
            "prefetch": [
                models.Prefetch(query=dense, using=DENSE, filter=self.query_filter, limit=limit),
                models.Prefetch(query=sparse, using=SPARSE, filter=self.query_filter, limit=limit),
            ],
            "query": models.FusionQuery(fusion=models.Fusion.RRF),
        }

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        """Finds the parents of the best-matching chunks.

        Args:
            query: The question.
            run_manager: LangChain callback manager (unused).

        Returns:
            Parent documents; metadata has `reference` (see `Reference.from_dict`) and adds
            `score`, `matched_chunk` and `matched_chunk_index` of the best chunk. In hybrid
            mode `score` is the RRF score, not a cosine similarity. With a reranker `score`
            is the reranker score and `retrieval_score` keeps the search score.

        Raises:
            RuntimeError: If a parent or a chunk payload is missing in the store.
        """
        result = self.client.query_points_groups(
            collection_name=self.chunks_collection,
            **self._query(query),
            group_by="metadata.parent_id",
            limit=self._limit,  # number of parents
            group_size=self._group_size,  # best chunks of each parent
            with_payload=True,
            with_lookup=models.WithLookup(
                collection=self.parents_collection, with_payload=True, with_vectors=False
            ),
        )

        documents: list[Document] = []
        chunks: list[list[dict[str, Any]]] = []  # best chunk payloads of each parent
        for group in result.groups:
            if group.lookup is None or group.lookup.payload is None:
                raise RuntimeError(f"Parent {group.id} missing in {self.parents_collection!r}")
            payloads: list[dict[str, Any]] = []
            for hit in group.hits:  # sorted, best first
                if hit.payload is None:
                    raise RuntimeError(f"Chunk {hit.id} has no payload")
                payloads.append(hit.payload)
            chunks.append(payloads)
            parent = group.lookup.payload
            documents.append(
                Document(
                    id=str(group.id),
                    page_content=parent["page_content"],
                    metadata={
                        **parent["metadata"],
                        "score": group.hits[0].score,
                        "matched_chunk": payloads[0]["page_content"],
                        "matched_chunk_index": payloads[0]["metadata"]["chunk_index"],
                    },
                )
            )
        return self._rerank(query, documents, chunks)

    def _rerank(
        self, query: str, documents: list[Document], chunks: list[list[dict[str, Any]]]
    ) -> list[Document]:
        """Rescores the documents with the reranker and keeps the best `k`.

        With `rerank_input="chunk"` every retrieved chunk of a parent is scored and the parent
        gets the best score; `matched_chunk` then points to that chunk.
        """
        if self.reranker is None or not documents:
            return documents[: self.k]
        if self.rerank_input == "parent":
            scores = self.reranker(query, [d.page_content for d in documents])
            for document, score in zip(documents, scores, strict=True):
                self._set_score(document, score)
        else:
            flat = [chunk for parent_chunks in chunks for chunk in parent_chunks]
            scores = self.reranker(query, [c["page_content"] for c in flat])
            offset = 0  # scores follow `flat`: each parent owns the next len(parent_chunks) of them
            for document, parent_chunks in zip(documents, chunks, strict=True):
                parent_scores = scores[offset : offset + len(parent_chunks)]
                offset += len(parent_chunks)
                score, best = max(zip(parent_scores, parent_chunks), key=lambda p: p[0])
                self._set_score(document, score)
                document.metadata["matched_chunk"] = best["page_content"]
                document.metadata["matched_chunk_index"] = best["metadata"]["chunk_index"]
        documents.sort(key=lambda d: d.metadata["score"], reverse=True)
        return documents[: self.k]

    @staticmethod
    def _set_score(document: Document, score: float) -> None:
        """Replaces the search score with the reranker score, keeping the former."""
        document.metadata["retrieval_score"] = document.metadata["score"]
        document.metadata["score"] = score
