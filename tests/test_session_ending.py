"""A session that ends by itself: what roomkit is told, and what the app does of it."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock

import pytest
from roomkit import RealtimeVoiceChannel, RoomKit, ToolRefusedError
from roomkit.voice import SessionEnding
from roomkit.voice.realtime.mock import MockRealtimeProvider, MockRealtimeTransport
from roomkit.voice.tts import MockTTSProvider
from vc_harness import VCSession, open_session, until

from roomkit_assistant.engine import Engine
from roomkit_assistant.engine_state import EngineState
from roomkit_assistant.engine_vc import _build_voice_channel
from roomkit_assistant.session_ending import quiet_seconds, register_session_end, session_ending

ON = {"idle_hangup_enabled": True, "idle_hangup_seconds": 15}

# -- settings ------------------------------------------------------------------


def test_a_silence_ends_a_session_the_wake_phrase_opened():
    assert session_ending(ON, by_wake_word=True) == SessionEnding(silence_seconds=15)


def test_no_silence_ends_a_session_the_user_started():
    """The quiet period is the wake word's: a session opened by hand is the user's to end."""
    assert session_ending(ON, by_wake_word=False) is None


@pytest.mark.parametrize("settings", [{}, {**ON, "idle_hangup_enabled": False}])
def test_nothing_ends_a_session_by_default(settings):
    assert session_ending(settings, by_wake_word=True) is None


def test_too_short_a_delay_is_raised_not_refused():
    """A 2 s trigger would cut the user off mid-thought."""
    assert quiet_seconds({**ON, "idle_hangup_seconds": 2}) == 5


# -- the session roomkit ends --------------------------------------------------


class _Engine(Engine):
    """An engine in session, whose stop is only counted."""

    def __init__(self) -> None:
        super().__init__()
        self.stops = 0
        self.notices: list[str] = []
        self.session_timed_out.connect(self.notices.append)
        self._state = EngineState.ACTIVE

    async def stop(self) -> None:
        self.stops += 1


@pytest.fixture
def engine(qapp):
    return _Engine()


async def _voice_channel(engine: Engine, ending: SessionEnding | None) -> VCSession:
    def build(*parts: Any) -> Any:
        return _build_voice_channel(*parts, ending)

    vc = await open_session(tts=MockTTSProvider(), reply=["Sure."], build_channel=build)
    engine._session_settings = ON
    register_session_end(vc.kit, engine)
    engine._channel, engine._session = vc.voice, vc.session
    await asyncio.sleep(0)  # the channel follows the session from the next turn of the loop
    return vc


async def test_a_silent_session_closes_and_says_why(engine):
    vc = await _voice_channel(engine, SessionEnding(silence_seconds=0.1))
    try:
        await until(lambda: engine.stops == 1)
        assert engine.notices == ["Session closed after 15s without activity."]
    finally:
        await vc.kit.close()


async def test_the_hang_up_tool_closes_the_session_without_a_notice(engine):
    vc = await _voice_channel(engine, None)
    try:
        assert "ok" in await engine._handle_engine_tool("end_conversation", {})
        assert engine.stops == 0  # the goodbye comes first
        await engine._handle_engine_tool("end_conversation", {})
        await until(lambda: engine.stops == 1)
        await asyncio.sleep(0.05)
        assert (engine.stops, engine.notices) == (1, [])
    finally:
        await vc.kit.close()


async def test_a_session_somebody_else_ends_is_left_to_them(engine):
    vc = await _voice_channel(engine, SessionEnding(silence_seconds=30))
    try:
        await vc.kit.leave(vc.session)
        await asyncio.sleep(0.05)
        assert (engine.stops, engine.notices) == (0, [])
    finally:
        await vc.kit.close()


async def test_hanging_up_without_a_session_is_refused(engine):
    with pytest.raises(ToolRefusedError):
        await engine._handle_engine_tool("end_conversation", {})


async def _realtime(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "roomkit_assistant.engine_realtime.session_ending",
        lambda _settings, *, by_wake_word: SessionEnding(silence_seconds=0.1),
    )
    engine._session_settings = ON
    # The app's kit, built for the session, ends it by its own handler.
    await _start_realtime_session(engine)


async def _start_realtime_session(engine: Engine) -> None:
    engine._session = await engine._start_session(
        RoomKit,
        RealtimeVoiceChannel,
        provider=MockRealtimeProvider(),
        transport=MockRealtimeTransport(),
        system_prompt="hi",
        voice="",
        sample_rate=24000,
        tools=[],
        tool_handler=None,
        settings=ON,
    )


@pytest.mark.parametrize(("mark", "by_wake_word"), [(0, True), (None, False)])
async def test_the_channel_is_told_who_opened_the_session(engine, monkeypatch, mark, by_wake_word):
    """The wake phrase's replay mark is what tells its sessions from the user's."""
    told: list[bool] = []

    def ending(_settings: dict, *, by_wake_word: bool) -> None:
        told.append(by_wake_word)

    monkeypatch.setattr("roomkit_assistant.engine_realtime.session_ending", ending)
    engine._capture_since = mark
    await _start_realtime_session(engine)
    try:
        assert told == [by_wake_word]
    finally:
        await engine._kit.close()


async def test_a_realtime_session_ends_the_same_way(engine, monkeypatch):
    await _realtime(engine, monkeypatch)
    try:
        await until(lambda: engine.stops == 1)
        assert engine.notices == ["Session closed after 15s without activity."]
    finally:
        await engine._kit.close()


@pytest.mark.parametrize("realtime", [True, False])
async def test_the_engine_closes_what_roomkit_already_ended(qapp, monkeypatch, caplog, realtime):
    engine = Engine()
    engine._state = EngineState.ACTIVE
    if realtime:
        await _realtime(engine, monkeypatch)
    else:
        vc = await _voice_channel(engine, SessionEnding(silence_seconds=0.1))
        engine._kit, engine._backend = vc.kit, vc.backend
        vc.backend.stop_listening = AsyncMock()  # the local backend's, which the mock lacks
    await until(lambda: engine.state == EngineState.IDLE, timeout=10)
    assert engine._session is None
    assert [record.message for record in caplog.records if record.levelname == "ERROR"] == []
    if engine._cleanup_monitor_task is not None:
        engine._cleanup_monitor_task.cancel()
    await engine.shutdown()  # the app's kit (the harness's here) closes with it


async def test_an_earlier_sessions_end_is_not_this_ones(engine):
    """The handler is the app's kit's, for its lifetime: an end roomkit reports
    for another session (an earlier one's, late) leaves this one alone."""
    from types import SimpleNamespace

    handlers: dict = {}

    class Kit:
        def on(self, name):
            return lambda fn: handlers.setdefault(name, fn)

    engine._session_settings = ON
    engine._session = SimpleNamespace(id="current")
    register_session_end(Kit(), engine)
    ended = handlers["voice_session_ended"]

    await ended(SimpleNamespace(data={"session_id": "earlier", "reason": "silence"}))
    engine._session = None
    await ended(SimpleNamespace(data={"session_id": "current", "reason": "silence"}))
    await asyncio.sleep(0)
    assert (engine.stops, engine.notices) == (0, [])

    engine._session = SimpleNamespace(id="current")
    await ended(SimpleNamespace(data={"session_id": "current", "reason": "silence"}))
    await until(lambda: engine.stops == 1)
    assert engine.notices == ["Session closed after 15s without activity."]


async def test_the_next_realtime_session_runs_on_the_same_kit_and_ends_once(engine, monkeypatch):
    """The watchdog's reconnect, another conversation: the voice channel is
    the new session's, on the app's kit, and the kit's one handler ends it
    once — the first session's end is not counted again."""
    await _realtime(engine, monkeypatch)
    kit = engine._kit
    try:
        await until(lambda: engine.stops == 1)
        await engine._detach_session()  # what the engine's cleanup does
        engine._session = None

        await _realtime(engine, monkeypatch)  # no "voice" already registered

        assert engine._kit is kit
        await until(lambda: engine.stops == 2)
        await asyncio.sleep(0.3)
        assert engine.stops == 2
        assert engine.notices == ["Session closed after 15s without activity."] * 2
    finally:
        await engine._detach_session()
        engine._state = EngineState.IDLE  # its stop only counts
        await engine.shutdown()
