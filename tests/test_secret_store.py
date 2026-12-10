"""Tests for the OS-keyring secret store facade."""

import pytest
from PySide6.QtCore import QSettings

from roomkit_assistant.secret_store import (
    SecretStore,
    get_secret_store,
    reset_secret_store_for_tests,
)


class _FakeKeyring:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.values: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, account: str) -> str | None:
        if self.fail:
            raise RuntimeError("backend unavailable")
        return self.values.get((service, account))

    def set_password(self, service: str, account: str, value: str) -> None:
        if self.fail:
            raise RuntimeError("backend unavailable")
        self.values[(service, account)] = value

    def delete_password(self, service: str, account: str) -> None:
        if self.fail:
            raise RuntimeError("backend unavailable")
        self.values.pop((service, account), None)


@pytest.fixture(autouse=True)
def reset_default_store():
    reset_secret_store_for_tests()
    yield
    reset_secret_store_for_tests()


def test_keyring_backend_round_trip():
    keyring = _FakeKeyring()
    store = SecretStore(service="svc", namespace="ns", keyring_backend=keyring)

    store.set_secret("openai_api_key", "sk-test")

    assert store.backend_name == "keyring"
    assert store.is_secure is True
    assert store.get_secret("openai_api_key") == "sk-test"
    assert keyring.values == {("svc", "ns:openai_api_key"): "sk-test"}


def test_delete_removes_keyring_and_fallback_values():
    keyring = _FakeKeyring()
    store = SecretStore(service="svc", namespace="ns", keyring_backend=keyring)
    fallback_store = SecretStore(service="svc", namespace="ns", keyring_backend=None)
    fallback_store.set_secret("token", "fallback-copy")
    store.set_secret("token", "secure-copy")

    store.delete_secret("token")

    assert store.get_secret("token") == ""
    assert fallback_store.get_secret("token") == ""
    assert keyring.values == {}


def test_qsettings_fallback_when_keyring_is_unavailable():
    store = SecretStore(service="svc", namespace="ns", keyring_backend=None)

    store.set_secret("api/key with odd chars", "secret")

    assert store.backend_name == "qsettings"
    assert store.is_secure is False
    assert store.fallback_reason == "keyring package is unavailable"
    assert store.get_secret("api/key with odd chars") == "secret"
    assert store.get_secret("missing", default="fallback") == "fallback"


def test_qsettings_fallback_survives_new_store_instance():
    first = SecretStore(service="svc", namespace="ns", keyring_backend=None)
    first.set_secret("oauth/server/tokens", '{"access_token":"x"}')

    second = SecretStore(service="svc", namespace="ns", keyring_backend=None)

    assert second.get_secret("oauth/server/tokens") == '{"access_token":"x"}'


def test_keyring_failure_falls_back_to_qsettings():
    store = SecretStore(service="svc", namespace="ns", keyring_backend=_FakeKeyring(fail=True))

    store.set_secret("token", "value")

    assert store.backend_name == "qsettings"
    assert "RuntimeError" in str(store.fallback_reason)
    assert store.get_secret("token") == "value"


def test_successful_keyring_write_removes_stale_fallback():
    fallback_store = SecretStore(service="svc", namespace="ns", keyring_backend=None)
    fallback_store.set_secret("token", "old")

    store = SecretStore(service="svc", namespace="ns", keyring_backend=_FakeKeyring())
    store.set_secret("token", "new")

    assert store.get_secret("token") == "new"
    assert fallback_store.get_secret("token") == ""


def test_a_value_written_while_the_keyring_was_locked_is_not_reverted():
    keyring = _FakeKeyring()
    store = SecretStore(service="svc", namespace="ns", keyring_backend=keyring)
    store.set_secret("token", "old")

    keyring.fail = True  # locked Secret Service: the new value goes to QSettings
    store.set_secret("token", "new")
    keyring.fail = False  # unlocked again; the keyring still holds "old"

    assert store.get_secret("token") == "new"
    # Next start: the fallback copy is moved into the keyring and dropped.
    restarted = SecretStore(service="svc", namespace="ns", keyring_backend=keyring)
    assert restarted.get_secret("token") == "new"
    assert keyring.values == {("svc", "ns:token"): "new"}
    assert not [k for k in QSettings().allKeys() if k.startswith("room/secrets")]


def test_a_fallback_copy_is_not_migrated_while_the_keyring_still_fails():
    keyring = _FakeKeyring(fail=True)
    store = SecretStore(service="svc", namespace="ns", keyring_backend=keyring)
    store.set_secret("token", "value")
    calls = []
    keyring.set_password = lambda *args: calls.append(args)

    assert store.get_secret("token") == "value"
    assert calls == []


def test_default_store_is_singleton():
    first = get_secret_store()
    second = get_secret_store()

    assert first is second


def test_fallback_keys_do_not_expose_secret_names():
    store = SecretStore(service="svc", namespace="ns", keyring_backend=None)
    store.set_secret("openai_api_key", "secret")

    keys = QSettings().allKeys()

    assert keys
    assert all("openai_api_key" not in key for key in keys)


class _RefusingKeyring(_FakeKeyring):
    """macOS when the user answers Deny: the item is there, reading it fails."""

    def __init__(self) -> None:
        super().__init__()
        self.refuse_reads = False

    def get_password(self, service: str, account: str) -> str | None:
        if self.refuse_reads:
            raise RuntimeError("User canceled the operation (-128)")
        return super().get_password(service, account)


def test_a_key_the_keychain_refused_to_read_is_not_deleted_by_saving_settings(monkeypatch):
    from roomkit_assistant import secret_store
    from roomkit_assistant.settings import load_settings, save_settings

    keyring = _RefusingKeyring()
    secret_store.set_secret_store_for_tests(SecretStore(keyring_backend=keyring))
    save_settings({"openai_api_key": "sk-kept"})
    keyring.refuse_reads = True
    secret_store.set_secret_store_for_tests(SecretStore(keyring_backend=keyring))

    settings = load_settings()
    assert settings["openai_api_key"] == ""  # what Settings shows
    save_settings(settings)  # Settings saved without touching the key

    keyring.refuse_reads = False
    secret_store.set_secret_store_for_tests(SecretStore(keyring_backend=keyring))
    assert load_settings()["openai_api_key"] == "sk-kept"


def test_an_mcp_servers_secret_the_keychain_refused_to_read_is_kept():
    import json

    from roomkit_assistant import secret_store
    from roomkit_assistant.settings import load_settings, save_settings

    keyring = _RefusingKeyring()
    secret_store.set_secret_store_for_tests(SecretStore(keyring_backend=keyring))
    server = {"id": "s1", "name": "Spotify", "command": "uvx", "env": "SPOTIFY_CLIENT_SECRET=abc"}
    server["headers"] = ""
    save_settings({"mcp_servers": json.dumps([server])})
    keyring.refuse_reads = True
    secret_store.set_secret_store_for_tests(SecretStore(keyring_backend=keyring))

    save_settings(load_settings())

    keyring.refuse_reads = False
    secret_store.set_secret_store_for_tests(SecretStore(keyring_backend=keyring))
    (loaded,) = json.loads(load_settings()["mcp_servers"])
    assert loaded["env"] == "SPOTIFY_CLIENT_SECRET=abc"


def test_a_key_refused_then_typed_again_is_saved():
    keyring = _RefusingKeyring()
    SecretStore(keyring_backend=keyring).set_secret("openai_api_key", "sk-old")
    keyring.refuse_reads = True
    store = SecretStore(keyring_backend=keyring)
    assert store.get_secret("openai_api_key") == ""

    store.set_secret("openai_api_key", "sk-new")
    store.delete_secret("openai_api_key")  # cleared on purpose, after it was written

    keyring.refuse_reads = False
    assert SecretStore(keyring_backend=keyring).get_secret("openai_api_key") == ""
