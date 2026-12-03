"""Retrieval: searches chunks, returns whole parents (PDF pages, MD sections, table blocks)."""

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.retrievers import BaseRetriever
from qdrant_client import QdrantClient, models


class ParentRetriever(BaseRetriever):
    """Searches chunks and returns up to `k` distinct parents, best match first.

    Attributes:
        client: Qdrant client.
        embeddings: Embedding model used for the query.
        chunks_collection: Collection with chunk vectors.
        parents_collection: Collection with parents.
        k: Maximum number of parents.
        query_filter: Optional filter on chunks, keys like `"metadata.source"`.
    """

    client: QdrantClient
    embeddings: Embeddings
    chunks_collection: str
    parents_collection: str
    k: int = 5
    query_filter: models.Filter | None = None

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        """Finds the parents of the best-matching chunks.

        Args:
            query: The question.
            run_manager: LangChain callback manager (unused).

        Returns:
            Parent documents; metadata has `reference` (see `Reference.from_dict`) and adds
            `score`, `matched_chunk` and `matched_chunk_index` of the best chunk.

        Raises:
            RuntimeError: If a parent or a chunk payload is missing in the store.
        """
        result = self.client.query_points_groups(
            collection_name=self.chunks_collection,
            query=self.embeddings.embed_query(query),
            query_filter=self.query_filter,
            group_by="metadata.parent_id",
            limit=self.k,  # number of parents
            group_size=1,  # only the best chunk of each parent
            with_payload=True,
            with_lookup=models.WithLookup(
                collection=self.parents_collection, with_payload=True, with_vectors=False
            ),
        )

        documents: list[Document] = []
        for group in result.groups:
            if group.lookup is None or group.lookup.payload is None:
                raise RuntimeError(f"Parent {group.id} missing in {self.parents_collection!r}")
            best_chunk = group.hits[0]
            if best_chunk.payload is None:
                raise RuntimeError(f"Chunk {best_chunk.id} has no payload")
            parent = group.lookup.payload
            documents.append(
                Document(
                    id=str(group.id),
                    page_content=parent["page_content"],
                    metadata={
                        **parent["metadata"],
                        "score": best_chunk.score,
                        "matched_chunk": best_chunk.payload["page_content"],
                        "matched_chunk_index": best_chunk.payload["metadata"]["chunk_index"],
                    },
                )
            )
        return documents
