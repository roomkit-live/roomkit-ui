"""OpenAI AI provider factory."""

from __future__ import annotations

from typing import Any

from roomkit_assistant.missing_key import MissingKeyError


def create(settings: dict) -> Any:
    """Create an OpenAI AI provider from settings."""
    from roomkit.providers.openai import OpenAIAIProvider, OpenAIConfig

    api_key = settings.get("openai_api_key", "")
    if not api_key:
        raise MissingKeyError("OpenAI API key is required. Open Settings to enter it.")
    return OpenAIAIProvider(
        OpenAIConfig(
            api_key=api_key,
            model=settings.get("vc_openai_model", "gpt-6-luna"),
        )
    )
