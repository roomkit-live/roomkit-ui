"""Stopping a session that is still connecting stops it — and only once.

stop() during CONNECTING ran the teardown alongside the pending start, which
then resumed: it either resurrected the session (ACTIVE with no transport)
or crashed on the MCP manager the teardown had cleared. Meanwhile a second
start() was accepted and two sessions shared the engine. A failed start set
ERROR before its teardown, so Start, Reset or the wake word could begin
another session while the first was still being released.

The start below runs the real realtime path up to the tool setup, where it
waits the way an MCP server that never answers keeps it waiting.
"""

import asyncio
from types import SimpleNamespace

import pytest
from roomkit.voice import VoiceSessionState

from roomkit_assistant.engine import Engine
from roomkit_assistant.engine_state import EngineState
from roomkit_assistant.toolset import ToolSet

_SETTINGS = {
    "conversation_mode": "realtime",
    "provider": "gemini",
    "api_key": "test-key",
    "aec_mode": "none",
}


def _soon(awaitable):
    """Fail rather than hang when a regression leaves something waiting."""
    return asyncio.wait_for(awaitable, timeout=5)


@pytest.fixture
def engine(qapp, monkeypatch):
    eng = Engine()
    eng.states = []
    eng.errors = []
    eng.state_changed.connect(eng.states.append)
    eng.error_occurred.connect(eng.errors.append)
    eng.tools_reached = asyncio.Event()
    eng.release_tools = asyncio.Event()
    eng.tool_setups = 0

    async def mcp_never_answers(settings):
        eng.tool_setups += 1
        eng.tools_reached.set()
        await eng.release_tools.wait()
        return ToolSet(builtin=[], cli=[], mcp=[])

    monkeypatch.setattr(eng, "_setup_tools", mcp_never_answers)
    yield eng
    if eng._cleanup_monitor_task is not None:
        eng._cleanup_monitor_task.cancel()


async def test_stop_while_connecting_stops_the_start(engine):
    start = asyncio.create_task(engine.start(_SETTINGS))
    await _soon(engine.tools_reached.wait())
    assert engine._transport is not None  # the start has built its transport

    await _soon(engine.stop())

    assert start.done() and start.exception() is None
    assert engine.state == EngineState.IDLE
    assert engine._transport is None
    assert engine.states == [
        EngineState.CONNECTING,
        EngineState.STOPPING,
        EngineState.IDLE,
    ]
    engine.release_tools.set()  # nothing is left waiting to resume
    await asyncio.sleep(0)
    assert engine.state == EngineState.IDLE


async def test_a_second_start_while_connecting_is_refused(engine):
    first = asyncio.create_task(engine.start(_SETTINGS))
    await _soon(engine.tools_reached.wait())

    await _soon(engine.start(_SETTINGS))

    assert engine.tool_setups == 1
    await _soon(engine.stop())
    await _soon(first)


async def test_new_calls_use_distinct_rooms_and_explicit_resume_keeps_its_room(engine):
    rooms = []
    for conversation_id in (None, None, "selected-thread"):
        engine.tools_reached.clear()
        start = asyncio.create_task(
            engine.start(
                _SETTINGS, conversation_id=conversation_id, resume_context="Selected context"
            )
        )
        await _soon(engine.tools_reached.wait())
        rooms.append(engine._room_id)
        assert "Selected context" in engine._compose_session_prompt(_SETTINGS)
        # A refused concurrent start cannot switch the room underneath this call.
        await engine.start(_SETTINGS, conversation_id="another-thread")
        assert engine._room_id == rooms[-1]
        await _soon(engine.stop())
        await _soon(start)
        assert engine._resume_context == ""
    assert rooms[0] != rooms[1]
    assert rooms[2] == "selected-thread"


async def test_nothing_starts_while_a_failed_start_is_torn_down(engine, monkeypatch):
    in_cleanup = asyncio.Event()
    finish_cleanup = asyncio.Event()
    real_cleanup = engine._cleanup

    async def slow_cleanup():
        in_cleanup.set()
        await finish_cleanup.wait()
        await real_cleanup()

    monkeypatch.setattr(engine, "_cleanup", slow_cleanup)
    failing = {**_SETTINGS, "api_key": ""}  # the provider refuses to build
    keys_missing: list[str] = []
    engine.key_missing.connect(keys_missing.append)
    start = asyncio.create_task(engine.start(failing))
    await _soon(in_cleanup.wait())

    assert engine.state == EngineState.STOPPING
    await _soon(engine.start(_SETTINGS))  # Start, the wake word: refused
    await _soon(engine.stop())  # Reset: refused, no second teardown
    assert engine.tool_setups == 0

    finish_cleanup.set()
    await _soon(start)
    assert engine.state == EngineState.ERROR
    assert engine.states[-2:] == [EngineState.STOPPING, EngineState.ERROR]
    # Reported once, after the teardown: a key not entered, not an error.
    assert engine.errors == []
    assert len(keys_missing) == 1 and "API key" in keys_missing[0]


# -- a session its provider gives up -------------------------------------------


async def _live(engine, monkeypatch):
    async def opened(_settings):
        engine._enter_active()

    monkeypatch.setattr(engine, "_start_realtime", opened)
    await _soon(engine.start(_SETTINGS))
    assert engine.state == EngineState.ACTIVE


async def test_a_lost_connection_ends_the_session(engine, monkeypatch):
    # roomkit ended the session and said why; the app stayed Live, deaf.
    await _live(engine, monkeypatch)
    session = SimpleNamespace(state=VoiceSessionState.ENDED)

    engine._on_provider_error(session, "connection_error", "socket closed")
    async with asyncio.timeout(5):
        while not engine.errors:
            await asyncio.sleep(0)

    assert engine.state == EngineState.IDLE
    assert len(engine.errors) == 1


async def test_an_error_the_session_survives_leaves_it_open(engine, monkeypatch):
    await _live(engine, monkeypatch)
    session = SimpleNamespace(state=VoiceSessionState.ACTIVE)

    engine._on_provider_error(session, "rate_limit", "slow down")
    await asyncio.sleep(0.05)

    assert engine.state == EngineState.ACTIVE
    assert len(engine.errors) == 1
    await _soon(engine.stop())


# -- quitting ------------------------------------------------------------------


async def test_a_stop_while_the_typed_session_closes_drops_the_waiting_start(engine, monkeypatch):
    # Live pressed, then the window closed while the typed session before it
    # was still closing: the stop was ignored and the microphone opened.
    closing, finish = asyncio.Event(), asyncio.Event()
    real_cleanup = engine._cleanup

    async def slow_cleanup():
        closing.set()
        await finish.wait()
        await real_cleanup()

    monkeypatch.setattr(engine, "_cleanup", slow_cleanup)
    engine._set_state(EngineState.READY)
    start = asyncio.create_task(engine.start(_SETTINGS))
    await _soon(closing.wait())

    await _soon(engine.stop())
    finish.set()
    await _soon(start)

    assert engine.state == EngineState.IDLE
    assert EngineState.CONNECTING not in engine.states


async def test_shutdown_waits_for_the_stop_already_running(engine, monkeypatch):
    # The window's close only schedules the stop: the loop ended before it did.
    await _live(engine, monkeypatch)
    finish, closed = asyncio.Event(), []
    real_cleanup = engine._cleanup

    async def slow_cleanup():
        await finish.wait()
        await real_cleanup()
        closed.append("session")

    class Model:
        def __init__(self, name):
            self.name = name

        async def close(self):
            closed.append(self.name)

    class SyncModel(Model):
        def close(self):
            closed.append(self.name)

    monkeypatch.setattr(engine, "_cleanup", slow_cleanup)
    engine._set_cached("stt", ("a",), Model("stt"))
    engine._set_cached("tts", ("b",), (Model("tts"), 24000))
    engine._set_cached("diarization", ("c",), SyncModel("diarization"))
    stop = asyncio.create_task(engine.stop())
    await asyncio.sleep(0)

    shutdown = asyncio.create_task(engine.shutdown())
    await asyncio.sleep(0.05)
    assert not shutdown.done()
    finish.set()
    await _soon(shutdown)

    assert stop.done()
    assert closed == ["session", "stt", "tts", "diarization"]
    assert engine._cached_models == {}
