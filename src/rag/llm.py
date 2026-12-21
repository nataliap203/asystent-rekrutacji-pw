"""Chat model factory: one builder per `LLM_PROVIDER`, selected through a registry.

To add a provider, write a `(settings) -> BaseChatModel` function, register it in `PROVIDERS`
and extend `Settings.llm_provider`.
"""

from collections.abc import Callable

from langchain_core.language_models import BaseChatModel

from rag.config import Settings

GCLOUD_KEY = "gcloud"
_GCLOUD_SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]


def _gcloud_token(credentials_file: str) -> str:
    """Fetches an access token from Google credentials.

    Args:
        credentials_file: Path to a credentials file; empty means Application Default
            Credentials.

    Returns:
        A fresh OAuth access token.
    """
    import google.auth
    from google.auth.transport.requests import Request

    if credentials_file:
        # pydantic-settings reads .env without exporting it, so google.auth would not see it.
        creds, _ = google.auth.load_credentials_from_file(credentials_file, scopes=_GCLOUD_SCOPES)
    else:
        creds, _ = google.auth.default(scopes=_GCLOUD_SCOPES)
    creds.refresh(Request())
    return creds.token


def _build_anthropic(settings: Settings) -> BaseChatModel:
    from langchain_anthropic import ChatAnthropic
    from pydantic import SecretStr

    return ChatAnthropic(
        model_name=settings.llm_model,
        api_key=SecretStr(settings.llm_api_key),
        max_retries=settings.max_retries,
    )


def _build_openai(settings: Settings) -> BaseChatModel:
    from langchain_openai import ChatOpenAI

    api_key = settings.llm_api_key
    if api_key == GCLOUD_KEY:
        api_key = _gcloud_token(settings.google_application_credentials)

    return ChatOpenAI(
        model=settings.llm_model,
        base_url=settings.llm_base_url,
        api_key=api_key,
        temperature=settings.llm_temperature,
        reasoning_effort=settings.llm_reasoning_effort or None,
        max_retries=settings.max_retries,
        # The API is otherwise inferred from the model name; Ollama and Gemini need
        # Chat Completions.
        use_responses_api=False,
    )


PROVIDERS: dict[str, Callable[[Settings], BaseChatModel]] = {
    "openai": _build_openai,
    "anthropic": _build_anthropic,
}


def build_llm(settings: Settings) -> BaseChatModel:
    """Creates the chat model client from the settings.

    Args:
        settings: Application settings (provider, endpoint, key, model, temperature, reasoning
            effort).

    Returns:
        The chat model of `settings.llm_provider`: `ChatOpenAI` (any OpenAI-compatible endpoint,
        also Ollama and Vertex AI) or `ChatAnthropic`.

    Raises:
        ValueError: If the provider is not registered in `PROVIDERS`.
    """
    try:
        builder = PROVIDERS[settings.llm_provider]
    except KeyError:
        raise ValueError(
            f"Unknown LLM_PROVIDER {settings.llm_provider!r}; expected one of {sorted(PROVIDERS)}"
        ) from None
    return builder(settings)
