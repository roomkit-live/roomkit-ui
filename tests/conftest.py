"""Shared fixtures: isolated QSettings so tests never touch real user config."""

import os
import time

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QSettings
from PySide6.QtWidgets import QWidget

from roomkit_ui import components
from roomkit_ui.secret_store import (
    SecretStore,
    reset_secret_store_for_tests,
    set_secret_store_for_tests,
)


@pytest.fixture(autouse=True)
def isolated_qsettings(tmp_path, monkeypatch):
    """Point QSettings at a per-test temp ini file under a test-only org name,
    the Hugging Face cache at an empty folder and home at an empty one: no
    test reads the user's models, voices, skills or conversations, so none
    passes or fails by what this computer holds."""
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hf-hub"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(
        "roomkit_ui.memory.conversations_db_path", lambda: tmp_path / "conversations.db"
    )
    QCoreApplication.setOrganizationName("RoomKitUI-Tests")
    QCoreApplication.setApplicationName("RoomKitUI-Tests")
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path))
    set_secret_store_for_tests(SecretStore(keyring_backend=None))
    yield
    reset_secret_store_for_tests()


@pytest.fixture(autouse=True)
def fresh_install_lookups():
    """What ``components`` keeps of the environment (uv, the version, a
    checkout) is looked up again: tests stand up environments of their own."""
    components.refresh()
    yield
    components.refresh()


class InlineJobs:
    """A wake-word job runner that runs each job at once, on the caller's thread.

    Keeps tests about *what* the listener and enroller decide synchronous;
    tests about *where* the work runs use the real SerialWorker.
    """

    def submit(self, job, on_done, on_error=None) -> None:
        try:
            result = job()
        except Exception as exc:
            if on_error is not None:
                on_error(exc)
            return
        on_done(result)

    def shutdown(self) -> None:
        pass


@pytest.fixture
def inline_jobs():
    return InlineJobs()


class _WindowShows(QObject):
    def __init__(self) -> None:
        super().__init__()
        self.shown: list[str] = []

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if (
            event.type() == QEvent.Type.Show
            and isinstance(watched, QWidget)
            and watched.isWindow()
        ):
            self.shown.append(type(watched).__name__)
        return False


@pytest.fixture
def window_shows(qapp):
    """Names of the widgets shown as windows of their own while the test runs.

    A widget made visible before it has a parent opens as a window: on
    Windows each one flashes on screen.
    """
    spy = _WindowShows()
    qapp.installEventFilter(spy)
    yield spy.shown
    qapp.removeEventFilter(spy)


@pytest.fixture
def utc_minus_4():
    """This computer's clock four hours behind UTC (Montréal in summer), for one test."""
    if not hasattr(time, "tzset"):
        pytest.skip("setting the local time zone needs time.tzset (POSIX)")
    previous = os.environ.get("TZ")
    os.environ["TZ"] = "<-04>4"
    time.tzset()
    yield
    if previous is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = previous
    time.tzset()
