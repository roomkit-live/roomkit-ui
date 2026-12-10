"""Local readiness check for the text chat's LLM; no API call or model load."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from roomkit_assistant.features import AI_PROVIDER_FEATURES, is_available
from roomkit_assistant.providers import llm_settings

_CLOUD = {
    "anthropic": ("Anthropic", "anthropic_api_key", "vc_anthropic_model"),
    "openai": ("OpenAI", "openai_api_key", "vc_openai_model"),
    "gemini": ("Gemini", "api_key", "vc_gemini_model"),
}
CONFIGURATION_HINT = "Settings → Conversation → Text chat"


def text_chat_unavailable(settings: dict) -> str:
    """A reason for the disabled input, or empty when its AI channel is configured."""
    settings = llm_settings(settings, "text")
    provider = settings.get("vc_llm_provider", "anthropic")
    if provider in _CLOUD:
        name, key, model_key = _CLOUD[provider]
        if not str(settings.get(key) or "").strip():
            return f"Add your {name} key in Settings…"
        # Omitted means the factory's default; a saved blank is not a model.
        if model_key in settings and not str(settings[model_key] or "").strip():
            return "Choose a chat model in Settings…"
    elif provider == "chatgpt":
        if not is_available("chatgpt"):
            return "Install the chat provider in Settings…"
        if not str(settings.get("vc_chatgpt_model") or "").strip():
            return "Choose a ChatGPT model in Settings…"
        from roomkit_assistant.chatgpt_account import chosen_account

        try:
            signed_in = chosen_account(settings) is not None
        except Exception:  # an unreadable account store reads as signed out
            signed_in = False
        if not signed_in:
            return "Sign in with ChatGPT in Settings…"
    elif provider == "local":
        if not str(settings.get("vc_local_model") or "").strip():
            return "Choose a local chat model in Settings…"
        try:
            url = urlparse(str(settings.get("vc_local_base_url", "http://localhost:11434/v1")))
            valid_url = url.scheme in ("http", "https") and bool(url.hostname)
            _ = url.port  # reject malformed ports as well as malformed host names
        except ValueError:
            valid_url = False
        if not valid_url:
            return "Configure your local server in Settings…"
    elif provider == "llamacpp":
        model = str(settings.get("vc_llamacpp_model") or "").strip()
        if model.lower().endswith(".gguf") and not Path(model).expanduser().is_file():
            return "Choose an available GGUF model in Settings…"
    else:
        return "Configure a chat model in Settings…"
    feature = AI_PROVIDER_FEATURES.get(provider)
    if feature and not is_available(feature):
        return "Install the chat provider in Settings…"
    return ""


def image_chat_unavailable(settings: dict) -> str:
    """Use roomkit's model metadata without opening a provider or making a request."""
    if reason := text_chat_unavailable(settings):
        return reason
    settings = llm_settings(settings, "text")
    name = settings.get("vc_llm_provider", "anthropic")
    if name not in _CLOUD:
        return ""  # Local endpoints report unsupported images in their response.
    model = settings.get(_CLOUD[name][2], "")
    try:
        entry = next((m for m in _chat_models(name) if m.id == model), None)
    except ImportError:
        return "Install the chat provider in Settings…"
    if entry is not None and entry.supports_vision is False:
        return "This model does not accept images. Choose a vision model in Settings."
    return ""


def _chat_models(provider: str) -> list[Any]:
    """roomkit's offline catalog of a cloud chat *provider* (no request, no key)."""
    if provider == "anthropic":
        from roomkit.providers.anthropic import AnthropicAIProvider

        return AnthropicAIProvider.available_models()
    if provider == "openai":
        from roomkit.providers.openai import OpenAIAIProvider

        return OpenAIAIProvider.available_models()
    from roomkit.providers.gemini import GeminiAIProvider

    return GeminiAIProvider.available_models()
