"""A GPT-Live transcript and capture follow audible PCM, including on joined calls."""

import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from roomkit.voice import AudioFrame

from roomkit_assistant.live_playback import LivePlayback

SPEECH = b"\x80\x00" * 480
QUIET = b"\x08\x00" * 480


async def tick():
    # The device hands a block from its thread to the loop, then the DAC timer fires.
    for _ in range(3):
        await asyncio.sleep(0)


async def test_captions_follow_two_queued_replies_and_keep_genuine_input():
    clock = LivePlayback()
    heard, shown = [], []
    mic = clock.pause_input(lambda who, frame: heard.append(frame.data))
    frame = AudioFrame(data=SPEECH)
    clock.caption(lambda: shown.append("first words"))
    clock.received(None, SPEECH)
    clock.caption(lambda: shown.append("first final"))
    clock.start_reply(None)
    clock.received(None, QUIET)
    clock.received(None, SPEECH)
    clock.caption(lambda: shown.append("second final"))

    clock.output(QUIET, 0, 0.02)
    await tick()
    mic(None, frame)
    assert heard == [SPEECH] and shown == []

    # The device plays the first packet in two blocks.
    clock.output(SPEECH[:480], 0, 0.01)
    await tick()
    assert shown == ["first words"]
    mic(None, frame)
    assert heard[-1] == bytes(len(SPEECH))
    clock.output(SPEECH[480:], 0, 0.01)
    await tick()
    assert shown == ["first words", "first final"]
    clock.output(SPEECH, 0, 0.02)
    await tick()
    assert shown[-1] == "second final"
    await asyncio.sleep(0.23)
    clock.output(QUIET, 0, 0.02)
    await tick()
    mic(None, frame)
    assert heard[-1] == SPEECH
    clock.close()


async def test_text_only_fallback_and_hangup_release_no_stale_captions(monkeypatch):
    monkeypatch.setattr("roomkit_assistant.live_playback._CAPTION_STALL_SECONDS", 0.02)
    clock = LivePlayback()
    shown = []
    clock.caption(lambda: shown.append("text only"))
    await asyncio.sleep(0.05)
    assert shown == ["text only"]
    clock.received(None, SPEECH)
    clock.caption(lambda: shown.append("muted output"))
    await asyncio.sleep(0.05)
    clock.start_reply(None)
    clock.caption(lambda: shown.append("first caption after mute"))
    assert shown == ["text only", "muted output"]
    clock.received(None, SPEECH)
    clock.caption(lambda: shown.append("audible again"))
    clock.output(SPEECH, 0, 0.02)
    await tick()
    assert shown == ["text only", "muted output", "first caption after mute", "audible again"]

    clock.start_reply(None)
    clock.caption(lambda: shown.append("stale"))
    clock.output(SPEECH, 0.05, 0.02)
    clock.close()
    await asyncio.sleep(0.07)
    assert (
        shown == ["text only", "muted output", "first caption after mute", "audible again"]
        and not clock.audible
    )


async def test_joined_call_uses_the_output_callback_after_queueing(monkeypatch):
    call = pytest.importorskip("roomkit_devices.call")
    import sounddevice

    from roomkit_assistant.call_mode import build_call_backend

    clock = LivePlayback()
    stream = Mock()
    monkeypatch.setattr(sounddevice, "RawOutputStream", stream)
    monkeypatch.setattr(call.CallAudioBackend, "_open_devices", lambda *_: None)
    backend = build_call_backend(
        {},
        [("browser", "Browser")],
        input_sample_rate=24000,
        output_sample_rate=24000,
        relayed=True,
        block_duration_ms=20,
        pause_on_playback=True,
        playback=clock,
    )
    backend._open_devices(None)
    monitor = backend._monitor
    try:
        shown = []
        clock.received(None, SPEECH)
        clock.caption(lambda: shown.append("spoken"))
        monitor.write(SPEECH, 24000, 1)
        await tick()
        assert not shown and not clock.audible
        # Fake PortAudio requests the queued samples for the output device.
        out = bytearray(len(SPEECH))
        stream.call_args.kwargs["callback"](
            out,
            480,
            SimpleNamespace(currentTime=10, outputBufferDacTime=10.03),
            None,
        )
        await tick()
        assert out == SPEECH and not shown
        await asyncio.sleep(0.05)
        assert shown == ["spoken"] and clock.audible
    finally:
        monitor.close()
        clock.close()
