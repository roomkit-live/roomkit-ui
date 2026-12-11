"""Other applications lowered while a Live session lasts (audio_focus, Settings → Audio)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

import roomkit_assistant.engine_vc as engine_vc_mod
import roomkit_assistant.widgets.main_window as main_window_mod
from roomkit_assistant import audio_focus
from roomkit_assistant.audio_focus import FADE_MS, WAKE_WORD, OtherApps

ON = {"lower_other_apps": True, "lower_other_apps_db": -15}


class FakeFocus:
    """roomkit's AudioFocus as the app uses it, for a roomkit that has none (0.121)."""

    def __init__(self, level: int) -> None:
        self.level = level
        self.holders: list[str] = []
        self.calls: list[tuple[str, str]] = []
        self.error: str | None = None
        self.closed = False

    async def request(self, holder: str) -> bool:
        self.calls.append(("request", holder))
        if holder not in self.holders:
            self.holders.append(holder)
        await asyncio.sleep(0)  # the provider's call
        return self.error is None

    async def abandon(self, holder: str) -> None:
        self.calls.append(("abandon", holder))
        if holder in self.holders:
            self.holders.remove(holder)

    async def close(self) -> None:
        self.closed = True
        self.holders.clear()


def other_apps(built: list[FakeFocus], reason: str | None = None) -> OtherApps:
    def build(level: int) -> FakeFocus:
        built.append(FakeFocus(level))
        return built[-1]

    return OtherApps(build=build, unavailable=lambda: reason)


async def settle() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


# -- the app's focus ------------------------------------------------------------


def test_off_by_default_nothing_is_built(qapp: Any) -> None:
    from roomkit_assistant.settings import load_setting

    built: list[FakeFocus] = []
    saved = {key: load_setting(key) for key in audio_focus.SETTING_KEYS}

    assert saved["lower_other_apps"] is False
    assert other_apps(built).for_session(saved) is None
    assert built == []


def test_the_saved_level_reads_back_as_a_number(qapp: Any) -> None:
    from roomkit_assistant.settings import load_setting, save_settings

    save_settings({"lower_other_apps": True, "lower_other_apps_db": -25})

    assert load_setting("lower_other_apps") is True
    assert load_setting("lower_other_apps_db") == -25


def test_an_install_that_cannot_lower_them_builds_nothing() -> None:
    built: list[FakeFocus] = []
    apps = other_apps(built, reason="Lowering other apps needs roomkit 0.122 or later.")

    assert apps.for_session(ON) is None
    assert built == []


def test_a_level_settings_does_not_offer_reads_as_the_default() -> None:
    assert audio_focus.level_db({"lower_other_apps_db": -40}) == -15
    assert audio_focus.level_db({"lower_other_apps_db": -25}) == -25


def test_lowering_needs_apple_silicon(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(audio_focus, "mac_ver", lambda: ("", ("", "", ""), "x86_64"))

    assert "Apple silicon" in (audio_focus.unavailable_reason() or "")


def test_every_session_holds_the_one_focus_of_the_app() -> None:
    built: list[FakeFocus] = []
    apps = other_apps(built)

    first = apps.for_session(ON)
    assert apps.for_session(ON) is first
    assert [focus.level for focus in built] == [-15]


async def test_another_level_waits_for_nobody_to_hold_the_focus() -> None:
    built: list[FakeFocus] = []
    apps = other_apps(built)
    first = apps.for_session(ON)
    await first.request("session-1")

    louder = {**ON, "lower_other_apps_db": -25}
    assert apps.for_session(louder) is first  # a session still holds it

    await first.abandon("session-1")
    second = apps.for_session(louder)
    await settle()
    assert second is not first and second.level == -25
    assert first.closed


async def test_the_wake_word_holds_them_down_until_the_start_ends() -> None:
    built: list[FakeFocus] = []
    apps = other_apps(built)

    apps.wake_word_heard(ON)
    await settle()
    focus = built[0]
    assert focus.holders == [WAKE_WORD]
    await focus.request("session-1")  # the session's transport

    apps.release_wake_word()
    await settle()
    assert focus.holders == ["session-1"]


async def test_a_start_ending_at_once_still_brings_them_back() -> None:
    built: list[FakeFocus] = []
    apps = other_apps(built)

    apps.wake_word_heard(ON)
    apps.release_wake_word()  # before the request even ran
    await settle()

    assert built[0].calls == [("request", WAKE_WORD), ("abandon", WAKE_WORD)]
    assert built[0].holders == []


def test_with_join_call_on_the_wake_word_lowers_nothing() -> None:
    built: list[FakeFocus] = []
    apps = other_apps(built)

    apps.wake_word_heard({**ON, "join_call": True})

    assert built == []


async def test_a_lowering_that_failed_is_said_once() -> None:
    built: list[FakeFocus] = []
    apps = other_apps(built)
    focus = apps.for_session(ON)
    focus.error = "this app may not record system audio"

    notice = apps.failure_notice()
    assert notice == "Other apps were not lowered: this app may not record system audio"
    assert apps.failure_notice() is None


async def test_quitting_brings_them_back() -> None:
    built: list[FakeFocus] = []
    apps = other_apps(built)
    apps.wake_word_heard(ON)

    await apps.close()

    assert built[0].closed
    assert built[0].holders == []


async def test_roomkit_s_focus_lowers_once_for_the_wake_word_and_the_session() -> None:
    try:
        from roomkit.voice import AudioFocus, AudioFocusConfig, MockDuckingProvider
    except ImportError:
        pytest.skip("roomkit without its audio focus (0.122)")
    provider = MockDuckingProvider()
    apps = OtherApps(
        build=lambda level: AudioFocus(
            provider, AudioFocusConfig(level_db=float(level), fade_ms=FADE_MS)
        ),
        unavailable=lambda: None,
    )

    apps.wake_word_heard(ON)
    focus = apps.for_session(ON)
    assert await focus.request("session-1")
    apps.release_wake_word()
    await settle()
    assert focus.lowered and focus.holders == ["session-1"]
    await focus.abandon("session-1")
    await apps.close()

    assert provider.calls == [("lower", -15.0, FADE_MS), ("restore", FADE_MS), ("close",)]


# -- the engine and the window -----------------------------------------------------


def test_a_voice_channel_session_holds_the_focus(qapp: Any, monkeypatch) -> None:
    from roomkit_assistant.engine import Engine

    built: list[FakeFocus] = []
    seen: list[dict] = []
    monkeypatch.setattr(engine_vc_mod, "local_audio_backend", lambda **kw: seen.append(kw))
    engine = Engine()
    engine._other_apps = other_apps(built)

    engine._build_vc_backend(ON, aec=None, output_sample_rate=24000)
    engine._build_vc_backend({}, aec=None, output_sample_rate=24000)

    assert seen[0]["audio_focus"] is built[0]
    assert "audio_focus" not in seen[1]  # a roomkit without the focus still opens it


def test_a_realtime_session_holds_the_focus(qapp: Any, monkeypatch) -> None:
    from roomkit.voice import backends
    from roomkit.voice.backends import LocalAudioBackend

    from roomkit_assistant.engine import Engine

    class Recording(LocalAudioBackend):
        def __init__(self, **kwargs: Any) -> None:
            self.focus = kwargs.pop("audio_focus", None)
            super().__init__(**kwargs)

    monkeypatch.setattr(backends, "LocalAudioBackend", Recording)
    built: list[FakeFocus] = []
    engine = Engine()
    engine._other_apps = other_apps(built)
    settings = {**ON, "provider": "gemini", "api_key": "test-key", "aec_mode": "webrtc"}

    engine._build_realtime_media(settings, "gemini", "webrtc")

    assert engine._transport.focus is built[0]


async def test_the_wake_word_lowers_them_only_for_a_start_under_way(
    qapp: Any, monkeypatch
) -> None:
    from PySide6.QtCore import QCoreApplication, QEvent

    from roomkit_assistant.widgets.main_window import MainWindow

    window = MainWindow()
    try:
        heard: list[str] = []
        monkeypatch.setattr(window._engine, "wake_word_heard", lambda: heard.append("heard"))
        monkeypatch.setattr(window._engine, "wake_word_start_ended", lambda: heard.append("ended"))
        monkeypatch.setattr(
            main_window_mod, "busy_reason", lambda: "A component is being installed."
        )
        window.start_from_wake_word("mark")  # refused: nothing lowered
        assert heard == []

        monkeypatch.setattr(
            window, "_on_start", lambda _mark: setattr(window, "_start_pending", True)
        )
        window.start_from_wake_word("mark")
        done = asyncio.get_running_loop().create_future()
        done.set_result(None)
        window._start_finished(done)
        assert heard == ["heard", "ended"]
    finally:
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


# -- Settings → Audio --------------------------------------------------------------


def test_settings_offer_the_switch_and_its_level(qapp: Any, monkeypatch) -> None:
    from roomkit_assistant.widgets.settings.audio_processing import AudioSettings

    monkeypatch.setattr(audio_focus, "unavailable_reason", lambda: None)
    page = AudioSettings({**ON, "lower_other_apps_db": -10}, ([], []))

    assert page.lower_other_apps.isChecked() and page.lower_other_apps_level.isEnabled()
    page.lower_other_apps_level.setCurrentIndex(page.lower_other_apps_level.findData(-25))
    page.lower_other_apps.setChecked(False)
    values = page.get_settings()
    assert values["lower_other_apps"] is False
    assert values["lower_other_apps_db"] == -25
    assert not page.lower_other_apps_level.isEnabled()


def test_settings_say_why_they_cannot_lower_them(qapp: Any, monkeypatch) -> None:
    from roomkit_assistant.widgets.settings.audio_processing import AudioSettings

    reason = "Lowering other apps needs roomkit 0.122 or later."
    monkeypatch.setattr(audio_focus, "unavailable_reason", lambda: reason)
    page = AudioSettings({}, ([], []))

    assert not page.lower_other_apps.isEnabled()
    assert not page.lower_other_apps_level.isEnabled()
    assert page.lower_other_apps.accessibleDescription() == reason
