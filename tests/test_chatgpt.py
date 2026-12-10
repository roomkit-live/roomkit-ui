"""Sign in with ChatGPT: the account, the sign-in flow, Settings and readiness."""

import asyncio
from dataclasses import dataclass

import pytest

pytest.importorskip("roomkit_auth")

from roomkit_auth import AuthError, SignInCancelledError  # noqa: E402

from roomkit_assistant import chatgpt_account  # noqa: E402


@dataclass(frozen=True)
class FakeAccount:
    id: str
    email: str | None = None
    connected: bool = True
    plan_usage: bool = True


@dataclass(frozen=True)
class FakeModel:
    id: str
    name: str


class FakeSignIn:
    def __init__(self, result=None, error=None):
        self.url = "http://127.0.0.1:1455/start"
        self.result, self.error = result, error
        self.cancelled = False

    async def wait(self):
        if self.cancelled:
            raise SignInCancelledError("cancelled")
        if self.error is not None:
            raise self.error
        return self.result

    def cancel(self):
        self.cancelled = True


class FakeManager:
    def __init__(self, accounts=(), sign_in=None, sign_out="revoked"):
        self._accounts = list(accounts)
        self._sign_in = sign_in
        self._sign_out = sign_out
        self.tokens_asked: list[str] = []

    def accounts(self):
        return self._accounts

    async def sign_in(self, account=None):
        return self._sign_in

    async def access_token(self, account):
        self.tokens_asked.append(account)
        return f"token-for-{account}"

    async def models(self, account):
        return [FakeModel("gpt-plan-a", "Plan A"), FakeModel("gpt-plan-b", "Plan B")]

    async def sign_out(self, account):
        return self._sign_out


@pytest.fixture
def fake(monkeypatch):
    def install(**kwargs):
        manager = FakeManager(**kwargs)
        monkeypatch.setattr(chatgpt_account, "manager", lambda: manager)
        monkeypatch.setattr(chatgpt_account, "flow", chatgpt_account.SignInFlow())
        return manager

    return install


def test_the_saved_account_is_used_else_the_first_connected(fake):
    fake(accounts=[FakeAccount("a", connected=False), FakeAccount("b"), FakeAccount("c")])

    assert chatgpt_account.chosen_account({"chatgpt_account": "c"}).id == "c"
    assert chatgpt_account.chosen_account({"chatgpt_account": "a"}).id == "b"
    assert chatgpt_account.chosen_account({}).id == "b"


def test_no_connected_account_is_none(fake):
    fake(accounts=[FakeAccount("a", connected=False)])

    assert chatgpt_account.chosen_account({}) is None


def test_the_token_is_asked_for_each_request(fake):
    manager = fake(accounts=[FakeAccount("a")])
    token = chatgpt_account.token_source("a")

    assert asyncio.run(token()) == "token-for-a"
    assert asyncio.run(token()) == "token-for-a"
    assert manager.tokens_asked == ["a", "a"]


def test_a_sign_in_opens_the_browser_and_returns_the_account(fake):
    fake(sign_in=FakeSignIn(result=FakeAccount("new", "me@example.com")))
    opened: list[str] = []

    account = asyncio.run(chatgpt_account.flow.run(opened.append))

    assert account.id == "new"
    assert opened == ["http://127.0.0.1:1455/start"]
    assert chatgpt_account.flow.pending is None
    assert chatgpt_account.flow.outcome == ("", "neutral")


def test_an_account_without_plan_usage_says_so(fake):
    fake(sign_in=FakeSignIn(result=FakeAccount("new", plan_usage=False)))

    asyncio.run(chatgpt_account.flow.run(lambda _url: None))

    assert chatgpt_account.flow.outcome[1] == "warning"


def test_a_cancelled_or_failed_sign_in_raises_nothing(fake):
    sign_in = FakeSignIn(result=FakeAccount("x"))
    fake(sign_in=sign_in)
    assert asyncio.run(chatgpt_account.flow.run(lambda _url: sign_in.cancel())) is None
    assert chatgpt_account.flow.outcome == ("Sign-in cancelled", "neutral")

    fake(sign_in=FakeSignIn(error=AuthError("denied")))
    assert asyncio.run(chatgpt_account.flow.run(lambda _url: None)) is None
    assert chatgpt_account.flow.outcome == ("Sign-in failed: denied", "error")


def test_a_sign_out_without_confirmed_revocation_says_so(fake):
    fake(sign_out="local_only")
    assert "could not confirm" in asyncio.run(chatgpt_account.sign_out("a"))
    fake(sign_out="revoked")
    assert asyncio.run(chatgpt_account.sign_out("a")) == ""


def test_the_card_offers_the_sign_in_then_the_sign_out(fake, qapp):
    from roomkit_assistant.widgets.settings.chatgpt_card import ChatGptCard

    fake(accounts=[])
    card = ChatGptCard({})
    assert card.manage.text() == "Continue with ChatGPT"
    assert card.status.text() == "Not signed in"
    assert card.get_settings() == {"chatgpt_account": ""}

    fake(accounts=[FakeAccount("b", "me@example.com")])
    card.refresh()
    assert card.manage.text() == "Sign out"
    assert "me@example.com" in card.status.text()
    assert card.get_settings() == {"chatgpt_account": "b"}


def test_the_card_shows_a_sign_in_still_waiting(fake, qapp):
    from roomkit_assistant.widgets.settings.chatgpt_card import ChatGptCard

    fake(accounts=[])
    chatgpt_account.flow.pending = FakeSignIn()
    card = ChatGptCard({})

    assert card.manage.isHidden() and not card.cancel.isHidden()
    assert "127.0.0.1" in card.link.text()
    card.cancel.click()
    assert chatgpt_account.flow.pending.cancelled


def test_the_model_list_comes_from_the_account(fake, qapp):
    from PySide6.QtWidgets import QComboBox, QLabel

    from roomkit_assistant.widgets.settings.llm_fields import _fill_chatgpt_models

    fake(accounts=[FakeAccount("a")])
    combo, note = QComboBox(), QLabel()
    combo.setEditable(True)

    asyncio.run(_fill_chatgpt_models(combo, note, {}))

    assert [combo.itemText(i) for i in range(combo.count())] == ["gpt-plan-a", "gpt-plan-b"]
    assert combo.currentText() == "gpt-plan-a"


def test_without_an_account_the_model_list_says_where_to_sign_in(fake, qapp):
    from PySide6.QtWidgets import QComboBox, QLabel

    from roomkit_assistant.widgets.settings.llm_fields import _fill_chatgpt_models

    fake(accounts=[])
    combo, note = QComboBox(), QLabel()
    combo.setEditable(True)
    combo.setCurrentText("gpt-saved")

    asyncio.run(_fill_chatgpt_models(combo, note, {}))

    assert "Sign in with ChatGPT" in note.text()
    assert combo.currentText() == "gpt-saved"


def test_text_chat_needs_a_model_and_an_account(fake, monkeypatch):
    from roomkit_assistant import text_chat

    monkeypatch.setattr(text_chat, "is_available", lambda _feature: True)
    fake(accounts=[])
    settings = {"text_llm_provider": "chatgpt", "text_chatgpt_model": ""}
    assert "Choose a ChatGPT model" in text_chat.text_chat_unavailable(settings)
    settings["text_chatgpt_model"] = "gpt-plan-a"
    assert "Sign in with ChatGPT" in text_chat.text_chat_unavailable(settings)
    fake(accounts=[FakeAccount("a")])
    assert text_chat.text_chat_unavailable(settings) == ""


def test_the_factory_refuses_without_an_account_or_a_model(fake):
    from roomkit_assistant.missing_key import MissingKeyError
    from roomkit_assistant.providers import chatgpt

    fake(accounts=[])
    with pytest.raises(MissingKeyError, match="Sign in"):
        chatgpt.create({"vc_chatgpt_model": "gpt-plan-a"})
    fake(accounts=[FakeAccount("a")])
    with pytest.raises(MissingKeyError, match="model"):
        chatgpt.create({})


def test_the_factory_runs_roomkit_s_responses_api_on_the_account_s_tokens(fake):
    from roomkit.providers.openai import OpenAIConfig

    if "token_source" not in OpenAIConfig.model_fields:
        pytest.skip("this roomkit has no Responses API nor token source yet")
    from roomkit_auth import CHATGPT_API_ROOT

    from roomkit_assistant.providers import chatgpt

    manager = fake(accounts=[FakeAccount("a")])
    config = chatgpt.config({"vc_chatgpt_model": "gpt-plan-a", "openai_api_key": "sk-unused"})

    assert config.api == "responses"
    assert config.base_url == CHATGPT_API_ROOT
    assert config.model == "gpt-plan-a"
    assert config.api_key is None
    assert asyncio.run(config.token_source()) == "token-for-a"
    assert manager.tokens_asked == ["a"]


def test_the_manager_opens_on_the_keychain_else_the_folder(monkeypatch):
    import roomkit_auth

    opened: list[str | None] = []
    unavailable = [False]

    class Manager:
        def __init__(self, directory, app_name, *, keychain=None):
            opened.append(keychain)
            if keychain is not None and unavailable[0]:
                raise roomkit_auth.KeychainUnavailableError("no Secret Service")

    monkeypatch.setattr(roomkit_auth, "ChatGpt", Manager)
    monkeypatch.setattr(chatgpt_account, "_in_file", set())
    chatgpt_account.open_manager()
    assert opened == ["roomkit assistant"] and not chatgpt_account.tokens_in_file()

    opened.clear()
    unavailable[0] = True
    chatgpt_account.open_manager()
    assert opened == ["roomkit assistant", None] and chatgpt_account.tokens_in_file()
