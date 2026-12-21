"""Settings loaded from the `.env` file and environment variables (pydantic-settings).

Variables set in the shell take precedence over `.env`; names are case-insensitive field names
(`TOP_K` -> `top_k`). Unknown variables are ignored. Only add settings that the system
already uses.
"""

from functools import lru_cache
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Chunking(BaseModel):
    """How documents are split into parents and chunks; changing it needs a re-ingest.

    Attributes:
        tokenizer: Hugging Face tokenizer of the embedding model, used to count tokens.
        chunk_tokens: Maximum tokens in an MD chunk (the heading prefix is extra).
        overlap_tokens: Tokens shared by consecutive MD chunks of one text.
        pdf_chunk_tokens: Maximum tokens in a PDF chunk, made of whole paragraphs and table
            rows without overlap (the title prefix is extra).
        md_whole_file_tokens: An MD file up to this many tokens is a single parent.
        md_parent_heading_level: In longer MD files, headings down to this level start a
            new parent (3 = `###`).
        csv_parent_tokens: Maximum tokens of a CSV parent (title and header included).
    """

    model_config = ConfigDict(frozen=True)

    tokenizer: str = "Qwen/Qwen3-Embedding-0.6B"
    chunk_tokens: int = Field(512, gt=0)
    overlap_tokens: int = Field(75, ge=0)
    pdf_chunk_tokens: int = Field(256, gt=0)
    md_whole_file_tokens: int = Field(1500, gt=0)
    md_parent_heading_level: int = Field(3, ge=1, le=6)
    csv_parent_tokens: int = Field(512, gt=0)

    @model_validator(mode="after")
    def _check_overlap(self) -> Self:
        if self.overlap_tokens >= self.chunk_tokens:
            raise ValueError("OVERLAP_TOKENS must be smaller than CHUNK_TOKENS")
        return self


class Settings(BaseSettings):
    """Application settings; field names match the variables in `.env`.

    Nested fields use `__`: `CHUNKING__CHUNK_TOKENS=512` sets `chunking.chunk_tokens`.
    A plain `CHUNKING` variable would be read as JSON of the whole section, so it must not be
    set to anything else.

    Attributes:
        llm_provider: Client library of the chat model: `openai` (any OpenAI-compatible
            endpoint: Ollama, vLLM, Vertex, OpenAI) or `anthropic` (Claude API).
        llm_base_url: OpenAI-compatible endpoint of the LLM (unused by `anthropic`); fallback
            for `embed_base_url`.
        llm_api_key: API key of the LLM; fallback for `embed_api_key` (except for `anthropic`).
        llm_model: Chat model that generates answers.
        llm_temperature: Sampling temperature (0 for reproducible evaluation).
        llm_reasoning_effort: `reasoning_effort` sent to the model (`"none"` turns off
            thinking in qwen3.5); empty means the parameter is not sent.
        max_retries: Retries of a failed LLM or embedding request, with backoff (e.g. after
            429 on a rate-limited API); 0 fails at once, which suits a local Ollama.
        embed_base_url: OpenAI-compatible endpoint of the embedding model.
        embed_api_key: API key for that endpoint.
        embed_model: Embedding model name.
        embed_query_instruction: Instruction added only to queries; empty disables it.
        data_dir: Default directory with documents to ingest.
        qdrant_url: `http://...`, `local:./.qdrant` or `:memory:`.
        collection: Prefix of the collection names.
        top_k: Default number of parents returned by retrieval.
        search_mode: `"hybrid"` fuses dense and BM25 results (RRF); `"dense"` uses vectors only.
        prefetch_limit: Chunks taken from each of the dense and BM25 searches before fusion.
        rerank: Rerank retrieved parents with a cross-encoder.
        rerank_model: Hugging Face cross-encoder used for reranking.
        rerank_candidates: Parents retrieved before reranking (the best `top_k` are kept).
        rerank_input: Text scored by the reranker: `"chunk"` (the best chunks of each parent,
            the parent gets the highest score; faster) or `"parent"` (what the LLM gets).
        rerank_chunks_per_parent: Chunks of each parent scored when `rerank_input` is
            `"chunk"`.
        rerank_max_length: Maximum tokens of a (question, text) pair; longer are truncated.
        rerank_batch_size: Pairs scored in one forward pass.
        bm25_avg_len: Assumed average chunk length in lemmas, for BM25 length normalization;
            changing it needs a re-ingest.
        rewrite_queries: Search queries the LLM writes from the question, searched besides
            the question itself and fused with RRF; 0 turns query rewriting off.
        recursion_limit: Maximum LangGraph supersteps of one agent run (a tool call takes ~2).
        search_limit: Maximum document searches in one agent turn (other tools are not
            counted); further searches are refused with a message and the model answers from
            what it has found.
        chunking: Splitting into parents and chunks.
    """

    model_config = SettingsConfigDict(
        env_file=".env", env_nested_delimiter="__", extra="ignore", frozen=True
    )

    llm_provider: Literal["openai", "anthropic"] = "openai"
    llm_base_url: str = "http://localhost:11434/v1"
    llm_api_key: str = "ollama"
    llm_model: str = "qwen3.5:4b"
    llm_temperature: float = Field(0.0, ge=0)
    llm_reasoning_effort: str = "none"
    google_application_credentials: str = ""
    max_retries: int = Field(0, ge=0)
    embed_base_url: str = ""
    embed_api_key: str = ""
    embed_model: str = "qwen3-embedding:0.6b"
    embed_query_instruction: str = ""
    data_dir: str = "data/raw"
    qdrant_url: str = "http://localhost:6333"
    collection: str = "docs"
    top_k: int = Field(5, gt=0)
    search_mode: Literal["dense", "hybrid"] = "hybrid"
    prefetch_limit: int = Field(20, gt=0)
    rerank: bool = False
    rerank_model: str = "sdadas/polish-reranker-roberta-v3"
    rerank_candidates: int = Field(20, gt=0)
    rerank_input: Literal["parent", "chunk"] = "chunk"
    rerank_chunks_per_parent: int = Field(3, gt=0)
    rerank_max_length: int = Field(8192, gt=0)
    rerank_batch_size: int = Field(1, gt=0)
    bm25_avg_len: float = Field(256.0, gt=0)
    rewrite_queries: int = Field(0, ge=0)
    recursion_limit: int = Field(25, gt=0)
    search_limit: int = Field(8, gt=0)
    chunking: Chunking = Chunking()

    @model_validator(mode="after")
    def _embed_fallback(self) -> Self:
        # Empty embedding endpoint/key means "same as the LLM" (the default setup with Ollama).
        if not self.embed_base_url:
            object.__setattr__(self, "embed_base_url", self.llm_base_url)
        if not self.embed_api_key:
            # The Anthropic key must not be sent to the embedding endpoint (Anthropic has none).
            key = "ollama" if self.llm_provider == "anthropic" else self.llm_api_key
            object.__setattr__(self, "embed_api_key", key)
        return self


def load_settings(env_file: str | None = ".env") -> Settings:
    """Loads the settings; variables set in the shell take precedence over `.env`.

    Args:
        env_file: Path to the `.env` file, or None to read only the environment.

    Returns:
        The loaded settings.

    Raises:
        pydantic.ValidationError: If a value has a wrong type or is out of range
            (a subclass of `ValueError`).
    """
    return Settings(_env_file=env_file)  # type: ignore[call-arg]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Returns the settings from `.env`, loaded once per process.

    Returns:
        The cached settings.
    """
    return load_settings()
