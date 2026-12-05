"""Shared fixtures: an offline word tokenizer, deterministic embeddings and settings."""

import hashlib
import math
import re

import pytest
from langchain_core.embeddings import Embeddings
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import WhitespaceSplit

from rag.config import Chunking, Settings, load_settings


@pytest.fixture
def tokenizer() -> Tokenizer:
    """Tokenizer where every whitespace-separated word is one token, so limits are countable."""
    tok = Tokenizer(WordLevel({"[UNK]": 0}, unk_token="[UNK]"))
    tok.pre_tokenizer = WhitespaceSplit()
    return tok


class BagOfWordsEmbeddings(Embeddings):
    """Deterministic embeddings: hashed word counts, L2-normalized.

    Texts sharing words get a high cosine similarity, so retrieval results are predictable.
    """

    dim = 256

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        for word in re.findall(r"\w+", text.lower()):
            index = int(hashlib.md5(word.encode()).hexdigest(), 16) % self.dim
            vector[index] += 1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embeds documents."""
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        """Embeds a query."""
        return self._embed(text)


@pytest.fixture
def embeddings() -> BagOfWordsEmbeddings:
    """Deterministic embeddings."""
    return BagOfWordsEmbeddings()


def word_lemmatize(text: str) -> list[str]:
    """Offline stand-in for Morfeusz: lowercased words, no lemmatization."""
    return re.findall(r"\w+", text.lower())


@pytest.fixture
def lemmatize():
    """Offline BM25 lemmatizer."""
    return word_lemmatize


@pytest.fixture
def chunking() -> Chunking:
    """Default chunking settings."""
    return Chunking()


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Settings from defaults only: no `.env` and no variables from the shell."""
    for name in list(Settings.model_fields) + ["llm_base_url", "llm_api_key"]:
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.delenv("CHUNKING", raising=False)
    return load_settings(env_file=None)
