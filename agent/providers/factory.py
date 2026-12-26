"""Settings-driven factory for provider-independent LLM instances."""

from __future__ import annotations

from backend.config import Settings

from agent.providers.base import LLMProvider, LLMProviderNotConfiguredError
from agent.providers.gemini import DEFAULT_GEMINI_MODEL, GeminiLLMProvider
from agent.providers.mock import MockLLMProvider


def create_llm_provider(settings: Settings) -> LLMProvider:
    """Instantiate the configured LLM provider without exposing secrets.

    - `mock`: deterministic zero-API-key provider for tests and local demos.
    - `gemini`: official Google Gemini REST provider (`gemini-3.8-flash` default).
    - `none`: fails explicitly so callers never accidentally treat a disabled
      LLM configuration as a working mock.
    - `openai`: clean stub until a vendor adapter is implemented;
      never echoes API keys in error messages.
    """
    provider = settings.llm_provider.strip().lower()
    if provider == "mock":
        return MockLLMProvider(model=settings.llm_model or "mock-twiggy-v1")

    if provider == "gemini":
        api_key = (settings.gemini_api_key or settings.llm_api_key).strip()
        if not api_key:
            raise LLMProviderNotConfiguredError(
                "LLM_PROVIDER='gemini' requires GEMINI_API_KEY to be set in the environment."
            )
        model = (settings.gemini_model or settings.llm_model or DEFAULT_GEMINI_MODEL).strip()
        return GeminiLLMProvider(
            api_key=api_key,
            model=model,
            timeout_seconds=settings.llm_timeout_seconds,
        )

    if provider == "none":
        raise LLMProviderNotConfiguredError(
            "No LLM provider is configured (LLM_PROVIDER=none). "
            "Set LLM_PROVIDER=mock for zero-key testing or configure a supported provider."
        )

    if provider == "openai":
        if not settings.llm_api_key:
            raise LLMProviderNotConfiguredError(
                "LLM_PROVIDER='openai' requires LLM_API_KEY to be set in the environment."
            )
        raise LLMProviderNotConfiguredError(
            "LLM_PROVIDER='openai' adapter is not implemented yet. "
            "Use LLM_PROVIDER=mock or LLM_PROVIDER=gemini."
        )

    raise LLMProviderNotConfiguredError(f"Unsupported LLM_PROVIDER: {provider!r}.")
