"""A session's audio runs without full garbage collections of the whole app.

One holds the GIL for 40 to 70 ms: the microphone lost that much, the echo
canceller was misaligned, and the assistant cut its own replies.
"""

import gc

import pytest

from roomkit_assistant.engine import Engine


@pytest.fixture
def engine(qapp):
    gc.unfreeze()
    eng = Engine()
    yield eng
    gc.unfreeze()
    if eng._cleanup_monitor_task is not None:
        eng._cleanup_monitor_task.cancel()


class _Backend:
    """Notes how many objects collections leave alone, at each step."""

    def __init__(self):
        self.frozen = {}

    async def connect(self, *_args, **_kwargs):
        self.frozen["connect"] = gc.get_freeze_count()
        return object()

    async def start_listening(self, _session):
        pass

    async def stop_listening(self, _session):
        self.frozen["stop"] = gc.get_freeze_count()

    async def disconnect(self, _session):
        pass

    def set_input_muted(self, *_args):
        pass


class _Voice:
    def bind_session(self, *_args):
        pass


async def test_a_voice_channel_session_is_spared_until_its_audio_ends(engine):
    backend = _Backend()
    engine._backend = backend

    await engine._listen(backend, _Voice(), object())
    await engine._cleanup()

    assert backend.frozen["connect"] > 10_000
    assert backend.frozen["stop"] > 10_000
    assert gc.get_freeze_count() == 0


async def test_a_realtime_session_is_spared_before_its_microphone_opens(engine):
    frozen = []

    class Channel:
        def __init__(self, channel_id, **_kwargs):
            self.channel_id = channel_id

        async def start_session(self, *_args, **_kwargs):
            frozen.append(gc.get_freeze_count())
            return object()

        async def end_session(self, _session):
            frozen.append(gc.get_freeze_count())

        async def close(self):
            pass

    class Store:
        async def room_exists(self, _room_id):
            return False

    class Kit:
        def __init__(self, telemetry=None, store=None):
            self.store = store or Store()

        def on(self, _event_type):
            return lambda handler: handler

        def register_channel(self, _channel):
            pass

        def unregister_channel(self, _channel_id):
            pass

        async def create_room(self, room_id):
            pass

        async def attach_channel(self, *_args):
            pass

        async def close(self):
            pass

    engine._session = await engine._start_session(
        Kit,
        Channel,
        provider=object(),
        transport=object(),
        system_prompt="",
        voice="",
        sample_rate=24000,
        tools=[],
        tool_handler=None,
    )
    await engine._cleanup()

    assert len(frozen) == 2 and min(frozen) > 10_000
    assert gc.get_freeze_count() == 0
