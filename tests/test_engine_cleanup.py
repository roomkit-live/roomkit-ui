"""Tests for the ordered teardown in Engine._cleanup.

The ordering encodes hard-won fixes: the engine closes TTS itself BEFORE the
session leaves the app's kit (its channels closed; skipping cached models),
and the VoiceChannel is built with close_providers=False so VoiceChannel.close()
skips STT/TTS (ElevenLabs double-close hang) while still closing the backend.
The engine no longer mutates the channel's provider/backend slots.  The kit
itself stays open for the next session.
"""

import asyncio

import pytest

from roomkit_assistant.engine import Engine


class _Recorder:
    def __init__(self):
        self.calls: list[tuple] = []

    def add(self, *entry):
        self.calls.append(entry)

    def names(self):
        return [c[0] for c in self.calls]


class _Channel:
    def __init__(self):
        self._stt = object()
        self._tts = object()
        self._backend = object()

    async def end_session(self, session):
        pass


class _Backend:
    def __init__(self, rec):
        self._rec = rec

    async def stop_listening(self, session):
        self._rec.add("backend.stop_listening")

    async def disconnect(self, session):
        self._rec.add("backend.disconnect")


class _Session:
    """What the session attached to the app's kit (session_kit.SessionKit)."""

    def __init__(self, rec, channel, *, owns_voice=True):
        self._rec = rec
        self._channel = channel
        self._owns_voice = owns_voice

    def owns(self, channel_id):
        return channel_id == "voice" and self._owns_voice

    async def detach(self):
        ch = self._channel
        self._rec.add("session.detach", ch._stt is None, ch._tts is None, ch._backend is not None)


class _TTS:
    def __init__(self, rec):
        self._rec = rec

    async def close(self):
        self._rec.add("tts.close")


class _MCP:
    def __init__(self, rec):
        self._rec = rec

    async def close_all(self):
        self._rec.add("mcp.close_all")


class _RealtimeChannel(_Channel):
    def __init__(self, rec):
        super().__init__()
        self._rec = rec

    async def end_session(self, session):
        self._rec.add("channel.end_session")


@pytest.fixture
def engine(qapp):
    eng = Engine()
    yield eng
    # post_cleanup_monitor is scheduled by _cleanup; don't leak it.
    if eng._cleanup_monitor_task is not None:
        eng._cleanup_monitor_task.cancel()


async def _run_cleanup(eng):
    await eng._cleanup()


async def test_voice_channel_teardown_order(engine):
    rec = _Recorder()
    ch = _Channel()
    engine._channel = ch
    engine._backend = _Backend(rec)
    engine._session = object()
    engine._session_kit = _Session(rec, ch)
    engine._tts = _TTS(rec)
    engine._mcp = _MCP(rec)

    await _run_cleanup(engine)

    names = rec.names()
    # Backend stops listening before disconnecting.
    assert names.index("backend.stop_listening") < names.index("backend.disconnect")
    # TTS closed before the session's channels (they can no longer reach it).
    assert names.index("tts.close") < names.index("session.detach")
    # MCP closed after the channels.
    assert names.index("session.detach") < names.index("mcp.close_all")
    # Engine does not detach providers anymore — the channel is built with
    # close_providers=False, so VoiceChannel.close() skips STT/TTS itself.
    # When the session leaves the kit the slots are all still populated.
    detach = next(c for c in rec.calls if c[0] == "session.detach")
    assert detach == ("session.detach", False, False, True)
    # Engine leaves the channel's provider/backend slots untouched.
    assert ch._stt is not None
    assert ch._tts is not None
    assert ch._backend is not None


async def test_realtime_teardown_ends_session(engine):
    rec = _Recorder()
    ch = _RealtimeChannel(rec)
    engine._channel = ch
    engine._session = object()
    engine._backend = None  # realtime mode has no separate backend
    engine._session_kit = _Session(rec, ch)

    await _run_cleanup(engine)

    assert "channel.end_session" in rec.names()
    assert rec.names().index("channel.end_session") < rec.names().index("session.detach")


async def test_cached_tts_is_not_closed(engine):
    rec = _Recorder()
    ch = _Channel()
    tts = _TTS(rec)
    engine._channel = ch
    engine._session_kit = _Session(rec, ch)
    engine._tts = tts
    # _build_tts caches the provider with its output rate.
    engine._cached_models["tts"] = (("tts", "pocket", "cpu"), (tts, 24000))

    await _run_cleanup(engine)

    assert "tts.close" not in rec.names()


class _Closes:
    def __init__(self, rec, name):
        self._rec = rec
        self._name = name

    async def close(self):
        self._rec.add(self._name)


async def test_the_llm_provider_is_closed_after_the_channels_and_the_agent(engine):
    # Since roomkit 0.115 an AIChannel leaves the provider it was handed open:
    # the engine closes it once no turn and no classifier can ask it.
    rec = _Recorder()
    ch = _Channel()
    engine._channel = ch
    engine._session_kit = _Session(rec, ch)
    engine._vc_agent = _Closes(rec, "agent.close")
    engine._ai_provider = _Closes(rec, "llm.close")

    await _run_cleanup(engine)

    names = rec.names()
    assert names.index("session.detach") < names.index("agent.close") < names.index("llm.close")
    assert names.count("llm.close") == 1
    assert engine._ai_provider is None


async def test_cleanup_nullifies_session_state(engine):
    ch = _Channel()
    rec = _Recorder()
    kit = object()
    engine._kit = kit
    engine._channel = ch
    engine._session = object()
    engine._session_kit = _Session(rec, ch)
    engine._transport = object()
    engine._partial_buffers["user"] = "leftover"
    engine._base_system_prompt = "prompt"
    engine._memory_recap = "## Memory of previous conversations"

    await _run_cleanup(engine)

    assert engine._channel is None
    assert engine._session is None
    assert engine._session_kit is None
    assert engine._kit is kit  # the app's, for the next session
    assert engine._transport is None
    assert engine._partial_buffers == {}
    assert engine._base_system_prompt == ""
    assert engine._memory_recap == ""


async def test_cleanup_cancels_engine_owned_tasks(engine):
    task = engine._create_owned_task(asyncio.sleep(60), name="test_owned_task")

    await _run_cleanup(engine)

    assert task.done()
    assert task.cancelled()


async def test_cleanup_does_not_cancel_unrelated_tasks(engine):
    task = asyncio.create_task(asyncio.sleep(60), name="unrelated_ui_task")

    try:
        await _run_cleanup(engine)

        assert not task.done()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


class _STT:
    def __init__(self, rec):
        self._rec = rec

    async def close(self):
        self._rec.add("stt.close")


async def test_a_cloud_tts_is_closed_after_a_cached_local_one(engine):
    # A Pocket session left its TTS in the cache; this ElevenLabs session's TTS
    # is not that instance and must be closed.
    rec = _Recorder()
    ch = _Channel()
    engine._cached_models["tts"] = (("tts", "pocket", "cpu"), (_TTS(rec), 24000))
    engine._channel = ch
    engine._session_kit = _Session(rec, ch)
    engine._tts = _TTS(rec)

    await _run_cleanup(engine)

    assert rec.names().count("tts.close") == 1


async def test_a_remote_stt_is_closed_and_a_cached_one_kept(engine):
    rec = _Recorder()
    ch = _Channel()
    engine._channel = ch
    engine._session_kit = _Session(rec, ch)
    engine._stt = _STT(rec)

    await _run_cleanup(engine)

    assert rec.names().count("stt.close") == 1
    assert engine._stt is None

    cached = _STT(rec)
    engine._cached_models["stt"] = (("stt", "model", "en", False, "cpu"), cached)
    engine._session_kit = _Session(rec, ch)
    engine._stt = cached

    await _run_cleanup(engine)

    assert rec.names().count("stt.close") == 1  # the cached one stays open


class _UnownedBackend:
    """A LocalAudioBackend built for a session whose voice channel is not on the kit yet."""

    def __init__(self, rec, name):
        self._rec = rec
        self._name = name

    async def close(self):
        self._rec.add(f"{self._name}.close")


async def test_a_stop_before_the_session_is_on_the_kit_closes_the_audio_backend(engine):
    # A stop while MCP servers connect lands before the channel is on the
    # kit; its close is what closes the transport (and its AEC) otherwise.
    rec = _Recorder()
    engine._transport = _UnownedBackend(rec, "transport")

    await _run_cleanup(engine)

    assert rec.names() == ["transport.close"]


async def test_a_vc_stop_before_the_session_is_on_the_kit_closes_its_backend(engine):
    rec = _Recorder()
    engine._backend = _UnownedBackend(rec, "backend")

    await _run_cleanup(engine)

    assert rec.names() == ["backend.close"]


async def test_a_backend_the_voice_channel_does_not_hold_yet_is_closed(engine):
    # The session holds the kit (its tools, its AI channel), but its voice
    # channel never got on it: nothing else closes the backend.
    rec = _Recorder()
    engine._backend = _UnownedBackend(rec, "backend")
    engine._session_kit = _Session(rec, _Channel(), owns_voice=False)

    await _run_cleanup(engine)

    assert rec.names() == ["backend.close", "session.detach"]


async def test_the_voice_channel_closes_the_backend_it_holds(engine):
    rec = _Recorder()
    engine._backend = _UnownedBackend(rec, "backend")
    engine._session_kit = _Session(rec, _Channel())

    await _run_cleanup(engine)

    assert rec.names() == ["session.detach"]
