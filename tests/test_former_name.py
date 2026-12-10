"""The one-time move off RoomKit UI's names: folder, settings, keyring, caches.

conftest points QSettings at the test's folder (both stores land there) and
HOME at an empty one; the keyring is a fake handed to ``migrate``.
"""

from __future__ import annotations

import json
import logging
import sys
import types

import pytest
from PySide6.QtCore import QCoreApplication, QSettings

from roomkit_assistant import former_name, paths, secret_store
from roomkit_assistant.secret_store import SecretStore, set_secret_store_for_tests
from roomkit_assistant.settings import load_settings

OLD_SERVICE, NEW_SERVICE = "RoomKit UI", "roomkit assistant"
API_KEY = "sk-old-secret-value"
GITHUB_TOKEN = "ghp-old-token-value"
OAUTH = '{"access_token": "old-oauth-value"}'
SERVER = {
    "id": "srv1",
    "name": "GitHub",
    "transport": "stdio",
    "command": "github-mcp",
    "env": "GITHUB_TOKEN=\nLOG_LEVEL=debug",
    "headers": "",
}


class _NoKeyringError(RuntimeError):
    pass


class FakeKeyring:
    """keyring's three calls over a dict, with what each call asked."""

    errors = types.SimpleNamespace(NoKeyringError=_NoKeyringError)

    def __init__(self, values=None, *, refuse=None, drop_writes=False) -> None:
        self.values: dict[tuple[str, str], str] = dict(values or {})
        self.refuse = refuse  # an exception raised by every read of the old service
        self.drop_writes = drop_writes
        self.calls: list[tuple[str, str, str]] = []

    def get_password(self, service, account):
        self.calls.append(("get", service, account))
        if self.refuse is not None and service == OLD_SERVICE:
            raise self.refuse
        return self.values.get((service, account))

    def set_password(self, service, account, value):
        self.calls.append(("set", service, account))
        if not self.drop_writes:
            self.values[(service, account)] = value

    def delete_password(self, service, account):
        self.calls.append(("delete", service, account))
        self.values.pop((service, account), None)


def _store(organization: str, application: str) -> QSettings:
    return QSettings(
        QSettings.defaultFormat(), QSettings.Scope.UserScope, organization, application
    )


def _old() -> QSettings:
    return _store("RoomKit", "RoomKit UI")


def _new() -> QSettings:
    return _store("roomkit", "roomkit assistant")


@pytest.fixture
def linux(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")


def _old_install() -> FakeKeyring:
    """What RoomKit UI left: its folder, settings and keyring entries."""
    folder = paths.former_data_dir()
    (folder / "skills" / "well-known" / "demo").mkdir(parents=True)
    (folder / "skills" / "well-known" / "demo" / "SKILL.md").write_text("# demo")
    (folder / "conversations.db").write_bytes(b"sqlite")
    old = _old()
    old.setValue("room/theme", "light")
    old.setValue("room/otlp_service_name", "roomkit-ui")
    old.setValue("room/mcp_servers", json.dumps([SERVER]))
    source = {"type": "local", "path": str(folder / "skills" / "well-known" / "demo")}
    old.setValue("room/skill_sources", json.dumps([source]))
    old.setValue("room/recording_output_dir", str(folder / "recordings"))
    old.sync()
    return FakeKeyring(
        {
            (OLD_SERVICE, "roomkit-ui:settings:openai_api_key"): API_KEY,
            (OLD_SERVICE, "roomkit-ui:mcp_server:srv1:env:GITHUB_TOKEN"): GITHUB_TOKEN,
            (OLD_SERVICE, "roomkit-ui:mcp_oauth:srv1:tokens"): OAUTH,
        }
    )


def _run(keyring) -> None:
    former_name.move_data_folder()
    former_name.migrate(keyring_backend=keyring)


def _load_as_the_app(keyring) -> dict:
    QCoreApplication.setOrganizationName(paths.SETTINGS_ORGANIZATION)
    QCoreApplication.setApplicationName(paths.SETTINGS_APPLICATION)
    set_secret_store_for_tests(SecretStore(keyring_backend=keyring))
    return load_settings()


def test_a_fresh_install_has_nothing_to_move_and_never_asks_the_keyring(linux):
    keyring = FakeKeyring()

    assert former_name.move_data_folder() is None
    former_name.migrate(keyring_backend=keyring)

    assert keyring.calls == []
    assert not paths.data_dir().exists()
    assert _new().allKeys() == ["former_name/keyring_moved"]


def test_the_former_install_moves_whole(linux, caplog):
    keyring = _old_install()
    old_folder, new_folder = paths.former_data_dir(), paths.data_dir()

    with caplog.at_level(logging.DEBUG):
        level, message = former_name.move_data_folder()
        former_name.migrate(keyring_backend=keyring)

    assert level == logging.INFO and str(new_folder) in message
    assert not old_folder.exists()
    assert (new_folder / "conversations.db").read_bytes() == b"sqlite"
    new = _new()
    assert new.value("room/theme") == "light"
    assert new.value("room/otlp_service_name") == "roomkit-assistant"
    # Paths saved into the former folder now name the same files in the new one.
    (source,) = json.loads(new.value("room/skill_sources"))
    assert source["path"] == str(new_folder / "skills" / "well-known" / "demo")
    assert new.value("room/recording_output_dir") == str(new_folder / "recordings")
    assert _old().value("room/theme") == "light"  # the former store stays
    # Every entry is under the new service and prefix, and gone from the old one.
    assert keyring.values == {
        (NEW_SERVICE, "roomkit-assistant:settings:openai_api_key"): API_KEY,
        (NEW_SERVICE, "roomkit-assistant:mcp_server:srv1:env:GITHUB_TOKEN"): GITHUB_TOKEN,
        (NEW_SERVICE, "roomkit-assistant:mcp_oauth:srv1:tokens"): OAUTH,
    }
    logged = caplog.text
    assert all(secret not in logged for secret in (API_KEY, GITHUB_TOKEN, OAUTH))

    settings = _load_as_the_app(keyring)
    assert settings["openai_api_key"] == API_KEY
    (server,) = json.loads(settings["mcp_servers"])
    assert "GITHUB_TOKEN=" + GITHUB_TOKEN in server["env"]


def test_on_macos_the_folder_keeps_the_name_the_app_shows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    (paths.former_data_dir() / "speakers").mkdir(parents=True)

    former_name.move_data_folder()

    assert (paths.data_dir() / "speakers").is_dir()
    assert paths.data_dir().name == "roomkit assistant"


def test_a_second_run_changes_nothing(linux):
    keyring = _old_install()
    _run(keyring)
    after_first = (dict(keyring.values), {k: _new().value(k) for k in _new().allKeys()})
    keyring.calls.clear()

    _run(keyring)

    assert keyring.calls == []  # the keyring is asked once, at the first run
    assert (keyring.values, {k: _new().value(k) for k in _new().allKeys()}) == after_first


def test_with_both_installs_present_the_new_one_is_kept(linux):
    keyring = _old_install()
    paths.data_dir().mkdir(parents=True)
    (paths.data_dir() / "conversations.db").write_bytes(b"new")
    new = _new()
    new.setValue("room/theme", "dark")
    new.sync()
    newer_key = (NEW_SERVICE, "roomkit-assistant:settings:openai_api_key")
    keyring.values[newer_key] = "sk-newer"

    level, _message = former_name.move_data_folder()
    former_name.migrate(keyring_backend=keyring)

    assert level == logging.WARNING
    assert (paths.data_dir() / "conversations.db").read_bytes() == b"new"
    assert (paths.former_data_dir() / "conversations.db").read_bytes() == b"sqlite"
    assert _new().value("room/theme") == "dark"  # never overwritten
    assert _new().value("room/mcp_servers") is None
    assert keyring.values[newer_key] == "sk-newer"
    assert (OLD_SERVICE, "roomkit-ui:settings:openai_api_key") not in keyring.values


def test_a_new_folder_holding_only_rebuilt_icons_does_not_stop_the_move(linux):
    _old_install()
    # An earlier start of the renamed app, which the move did not cover.
    (paths.data_dir() / "cache").mkdir(parents=True)
    (paths.data_dir() / "cache" / "chevron.svg").write_text("<svg/>")
    (paths.data_dir() / ".DS_Store").write_bytes(b"")

    level, message = former_name.move_data_folder()

    assert level == logging.INFO and "Moved" in message
    assert not paths.former_data_dir().exists()
    assert (paths.data_dir() / "conversations.db").read_bytes() == b"sqlite"
    assert not (paths.data_dir() / "cache" / "chevron.svg").exists()


def test_secrets_kept_in_the_settings_take_the_new_prefix(linux):
    old = _old()
    old.setValue("room/theme", "light")
    old.setValue(secret_store.fallback_key("roomkit-ui:settings:openai_api_key"), API_KEY)
    old.sync()

    _run(FakeKeyring())

    new_key = secret_store.fallback_key("roomkit-assistant:settings:openai_api_key")
    assert _new().value(new_key) == API_KEY
    assert not _new().contains(secret_store.fallback_key("roomkit-ui:settings:openai_api_key"))
    assert not _old().contains(secret_store.fallback_key("roomkit-ui:settings:openai_api_key"))
    assert _load_as_the_app(None)["openai_api_key"] == API_KEY


def test_a_refusing_keyring_is_asked_again_three_starts_at_most(linux):
    keyring = _old_install()
    keyring.refuse = PermissionError("denied")

    for _start in range(3):
        former_name.migrate(keyring_backend=keyring)
        # One refusal ends the pass: no cascade of questions.
        assert [c for c in keyring.calls if c[1] == OLD_SERVICE] == [keyring.calls[0]]
        keyring.calls.clear()
    former_name.migrate(keyring_backend=keyring)

    assert keyring.calls == []
    assert (OLD_SERVICE, "roomkit-ui:settings:openai_api_key") in keyring.values  # kept


def test_no_keyring_backend_means_nothing_to_move(linux):
    keyring = _old_install()
    keyring.refuse = _NoKeyringError("no backend")

    former_name.migrate(keyring_backend=keyring)
    keyring.calls.clear()
    former_name.migrate(keyring_backend=keyring)

    assert keyring.calls == []


def test_an_entry_the_new_service_does_not_keep_stays_under_the_old_one(linux):
    keyring = _old_install()
    keyring.drop_writes = True

    former_name.migrate(keyring_backend=keyring)

    assert keyring.values[(OLD_SERVICE, "roomkit-ui:settings:openai_api_key")] == API_KEY
    assert not any(call[0] == "delete" for call in keyring.calls)
    assert not _new().value("former_name/keyring_moved", False, type=bool)


def test_the_camera_helper_bundle_of_the_former_name_is_dropped(linux):
    cache = paths.data_dir() / "cache" / "macos-app" / "abc123"
    (cache / "RoomKit UI.app" / "Contents").mkdir(parents=True)
    (cache / "roomkit assistant.app").mkdir()

    former_name.migrate(keyring_backend=None)

    assert not (cache / "RoomKit UI.app").exists()
    assert (cache / "roomkit assistant.app").exists()


def test_a_failing_step_does_not_stop_the_others(linux, monkeypatch):
    keyring = _old_install()
    monkeypatch.setattr(former_name, "_copy_settings", _raise)

    former_name.migrate(keyring_backend=keyring)

    assert (NEW_SERVICE, "roomkit-assistant:settings:openai_api_key") in keyring.values


def _raise(*_args):
    raise OSError("disk full")
