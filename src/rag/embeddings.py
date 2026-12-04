"""Embeddings through an OpenAI-compatible endpoint, shared by ingest and retrieval."""

from langchain_openai import OpenAIEmbeddings

from rag.config import Settings


def format_query(query: str, instruction: str) -> str:
    r"""Formats a query as recommended for qwen3-embedding.

    Args:
        query: The user's question.
        instruction: Task description; an empty string disables it.

    Returns:
        `"Instruct: {instruction}\nQuery: {query}"`, or the bare query without an instruction.
    """
    if not instruction:
        return query
    return f"Instruct: {instruction}\nQuery: {query}"


class InstructedEmbeddings(OpenAIEmbeddings):
    """OpenAI embeddings that prepend an instruction to queries but not to documents.

    Attributes:
        query_instruction: Instruction added to every query; empty means none.
    """

    query_instruction: str = ""

    def embed_query(self, text: str, **kwargs) -> list[float]:
        """Embeds a query together with `query_instruction`.

        Args:
            text: The query.
            **kwargs: Passed on to `OpenAIEmbeddings.embed_query`.

        Returns:
            The query vector.
        """
        return super().embed_query(format_query(text, self.query_instruction), **kwargs)


def build_embeddings(settings: Settings) -> InstructedEmbeddings:
    """Creates the embeddings client from the settings.

    Args:
        settings: Application settings (model, endpoint, key, query instruction).

    Returns:
        A configured `InstructedEmbeddings`.
    """
    return InstructedEmbeddings(
        model=settings.embed_model,
        base_url=settings.embed_base_url,
        api_key=settings.embed_api_key,
        query_instruction=settings.embed_query_instruction,
        check_embedding_ctx_length=False,  # send text, not tokens (Ollama API)
        chunk_size=32,  # texts per request
        max_retries=settings.max_retries,
    )
