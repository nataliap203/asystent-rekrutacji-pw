"""Settings loaded from the `.env` file and environment variables.

Only add settings that the system already uses.
"""

import os
from dataclasses import dataclass
from functools import lru_cache

from dotenv import load_dotenv


def _env(name: str, default: str) -> str:
    """Reads an environment variable.

    Args:
        name: Variable name.
        default: Value used when the variable is unset or empty.

    Returns:
        The variable's value or `default`.
    """
    return os.getenv(name) or default


@dataclass(frozen=True)
class Settings:
    """Application settings; field names match the variables in `.env`.

    Attributes:
        embed_base_url: OpenAI-compatible endpoint of the embedding model.
        embed_api_key: API key for that endpoint.
        embed_model: Embedding model name.
        embed_query_instruction: Instruction added only to queries; empty disables it.
        data_dir: Default directory with documents to ingest.
        qdrant_url: `http://...`, `local:./.qdrant` or `:memory:`.
        collection: Prefix of the collection names.
        top_k: Default number of parents returned by retrieval.
    """

    embed_base_url: str
    embed_api_key: str
    embed_model: str
    embed_query_instruction: str
    data_dir: str
    qdrant_url: str
    collection: str
    top_k: int


def load_settings(env_file: str | None = ".env") -> Settings:
    """Loads the settings; variables set in the shell take precedence over `.env`.

    Args:
        env_file: Path to the `.env` file, or None to read only the environment.

    Returns:
        The loaded settings.

    Raises:
        ValueError: If `TOP_K` is not an integer.
    """
    if env_file:
        load_dotenv(env_file, override=False)

    llm_base_url = _env("LLM_BASE_URL", "http://localhost:11434/v1")
    return Settings(
        embed_base_url=_env("EMBED_BASE_URL", llm_base_url),
        embed_api_key=_env("EMBED_API_KEY", _env("LLM_API_KEY", "ollama")),
        embed_model=_env("EMBED_MODEL", "qwen3-embedding:0.6b"),
        # `os.getenv`, because an empty value must disable the instruction.
        embed_query_instruction=os.getenv(
            "EMBED_QUERY_INSTRUCTION",
            "Given a question, retrieve passages from the documents that answer it",
        ),
        data_dir=_env("DATA_DIR", "data/raw"),
        qdrant_url=_env("QDRANT_URL", "http://localhost:6333"),
        collection=_env("COLLECTION", "docs"),
        top_k=int(_env("TOP_K", "5")),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Returns the settings from `.env`, loaded once per process.

    Returns:
        The cached settings.
    """
    return load_settings()
