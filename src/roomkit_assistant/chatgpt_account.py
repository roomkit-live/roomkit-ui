"""Sign in with ChatGPT: the user's ChatGPT plan as the assistant's model.

roomkit-auth signs the user in through their browser (a listener on
127.0.0.1 that OpenAI sends the browser back to), keeps the account and
renews its token; roomkit's OpenAI provider asks for that token before each
request, on the Responses API, the only one this sign-in serves.  The app
keeps only which account it uses (``chatgpt_account``), never a token.

One manager serves the app (``manager()``): a sign-in started in Settings
outlives the dialog, and the session asks the same manager for its tokens.
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from roomkit_assistant.features import require
from roomkit_assistant.paths import data_dir

if TYPE_CHECKING:
    from pathlib import Path

    from roomkit_auth import Account, ChatGpt, SignIn

logger = logging.getLogger(__name__)

ACCOUNT_SETTING = "chatgpt_account"
APP_NAME = "roomkit assistant"
# The keychain service of the app's other secrets (secret_store.py).
KEYCHAIN_SERVICE = "roomkit assistant"
_in_file: set[bool] = set()
# OpenAI's guidelines for this sign-in name its action so.
SIGN_IN_LABEL = "Continue with ChatGPT"


def auth_dir() -> Path:
    return data_dir() / "auth"


@functools.cache
def manager() -> ChatGpt:
    """The app's one account manager; FeatureUnavailableError without roomkit-auth."""
    return open_manager()


def open_manager() -> ChatGpt:
    """Open the account manager: on the keychain, else on its folder.

    The account's tokens go to the system keychain beside the app's other
    secrets (the folder keeps only who is signed in and the renewal lock).
    Without a keychain (Linux with no Secret Service), the folder keeps them,
    owner-only, and Settings says so (``tokens_in_file``)."""
    require("chatgpt")
    from roomkit_auth import ChatGpt, KeychainUnavailableError

    try:
        return ChatGpt(auth_dir(), APP_NAME, keychain=KEYCHAIN_SERVICE)
    except KeychainUnavailableError as exc:
        logger.warning("No system keychain for the ChatGPT account (%s): using its folder", exc)
        _in_file.add(True)
        return ChatGpt(auth_dir(), APP_NAME)


def tokens_in_file() -> bool:
    """Whether the account's tokens live in its folder rather than a keychain."""
    return bool(_in_file)


def accounts() -> list[Account]:
    """The accounts signed in on this computer, signed out ones included."""
    return manager().accounts()


def chosen_account(settings: dict[str, Any]) -> Account | None:
    """The account the app runs on: the one saved, else the first connected."""
    connected = [account for account in accounts() if account.connected]
    saved = str(settings.get(ACCOUNT_SETTING) or "")
    return next((a for a in connected if a.id == saved), connected[0] if connected else None)


def token_source(account_id: str) -> Callable[[], Awaitable[str]]:
    """What roomkit asks before each request: the account's current token."""
    auth = manager()

    async def token() -> str:
        return await auth.access_token(account_id)

    return token


class SignInFlow:
    """The one sign-in in progress, owned by the app rather than the dialog
    that started it: Settings may close while the browser is still open."""

    def __init__(self) -> None:
        self.pending: SignIn | None = None
        self.outcome: tuple[str, str] = ("", "neutral")

    async def run(self, open_url: Callable[[str], object]) -> Account | None:
        """Open the browser on the sign-in and wait for its return.  Errors
        become the outcome Settings shows; nothing raises to the caller."""
        if self.pending is not None:
            return None
        from roomkit_auth import AuthError, SignInCancelledError

        self.outcome = ("Waiting for your browser…", "neutral")
        try:
            self.pending = await manager().sign_in()
            open_url(self.pending.url)
            account = await self.pending.wait()
        except SignInCancelledError:
            self.outcome = ("Sign-in cancelled", "neutral")
            return None
        except AuthError as exc:
            self.outcome = (f"Sign-in failed: {exc}", "error")
            return None
        finally:
            self.pending = None
        if not account.plan_usage:
            self.outcome = ("Signed in, but this account did not allow plan usage", "warning")
        else:
            self.outcome = ("", "neutral")
        return account

    @property
    def url(self) -> str:
        return self.pending.url if self.pending is not None else ""

    def cancel(self) -> None:
        if self.pending is not None:
            self.pending.cancel()


flow = SignInFlow()


async def sign_out(account_id: str) -> str:
    """Revoke the account's tokens; what is left locally is its identity only."""
    from roomkit_auth import AuthError

    try:
        result = await manager().sign_out(account_id)
    except AuthError as exc:
        return f"Sign-out failed: {exc}"
    if result == "local_only":
        return "Signed out here; OpenAI could not confirm the revocation"
    return ""
