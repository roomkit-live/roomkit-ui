"""ChatGPT AI provider factory: the user's ChatGPT plan, through roomkit's
OpenAI provider on the Responses API with the signed-in account's tokens."""

from __future__ import annotations

from typing import Any

from roomkit_assistant.missing_key import MissingKeyError


def config(settings: dict) -> Any:
    """The OpenAI config for the account chosen in Settings → Providers."""
    from roomkit.providers.openai import OpenAIConfig
    from roomkit_auth import CHATGPT_API_ROOT

    from roomkit_assistant.chatgpt_account import chosen_account, token_source

    account = chosen_account(settings)
    if account is None:
        raise MissingKeyError("Sign in with ChatGPT in Settings → Providers & keys.")
    model = str(settings.get("vc_chatgpt_model") or "").strip()
    if not model:
        raise MissingKeyError("Choose a ChatGPT model in Settings.")
    return OpenAIConfig(
        api="responses",
        token_source=token_source(account.id),
        # The only root these tokens may go to (roomkit-auth's rule).
        base_url=CHATGPT_API_ROOT,
        model=model,
    )


def create(settings: dict) -> Any:
    from roomkit.providers.openai import OpenAIAIProvider

    return OpenAIAIProvider(config(settings))
