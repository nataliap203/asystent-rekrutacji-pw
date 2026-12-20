"""Settings: defaults, nested chunking variables, validation."""

import pytest
from pydantic import ValidationError

from rag.config import Chunking, load_settings


def test_defaults(settings):
    assert settings.embed_base_url == settings.llm_base_url
    assert settings.embed_api_key == settings.llm_api_key
    assert settings.top_k == 5
    assert settings.chunking == Chunking()


def test_anthropic_provider_builds_claude_and_keeps_its_key_from_embeddings(settings, monkeypatch):
    from langchain_anthropic import ChatAnthropic

    from rag.generation import build_llm

    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("LLM_API_KEY", "sk-ant-secret")
    monkeypatch.setenv("LLM_MODEL", "claude-haiku-5-5")
    loaded = load_settings(env_file=None)

    llm = build_llm(loaded)

    assert isinstance(llm, ChatAnthropic)
    assert llm.model == "claude-haiku-5-5"
    assert loaded.embed_api_key != "sk-ant-secret"


def test_nested_chunking_variable_overrides_one_field(settings, monkeypatch):
    monkeypatch.setenv("CHUNKING__CSV_PARENT_TOKENS", "300")
    chunking = load_settings(env_file=None).chunking
    assert chunking.csv_parent_tokens == 300
    assert chunking.chunk_tokens == Chunking().chunk_tokens


def test_env_file(settings, tmp_path):
    env = tmp_path / ".env"
    env.write_text("TOP_K=7\nCHUNKING__MD_PARENT_HEADING_LEVEL=2\n")
    loaded = load_settings(env_file=str(env))
    assert loaded.top_k == 7
    assert loaded.chunking.md_parent_heading_level == 2


def test_empty_query_instruction_disables_it(settings, monkeypatch):
    monkeypatch.setenv("EMBED_QUERY_INSTRUCTION", "")
    assert load_settings(env_file=None).embed_query_instruction == ""


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("CHUNKING__OVERLAP_TOKENS", "600"),
        ("CHUNKING__MD_PARENT_HEADING_LEVEL", "9"),
        ("CHUNKING__CHUNK_TOKENS", "0"),
        ("TOP_K", "abc"),
    ],
)
def test_invalid_values(settings, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError):
        load_settings(env_file=None)


def test_chunking_validates_on_its_own():
    with pytest.raises(ValidationError):
        Chunking(chunk_tokens=10, overlap_tokens=10)
