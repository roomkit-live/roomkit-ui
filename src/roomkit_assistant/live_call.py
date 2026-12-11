"""GPT-Live call audio on macOS. Imported only when joining a call."""

from __future__ import annotations

import logging
from typing import Any

from roomkit.voice import AudioReceivedCallback, VoiceSession
from roomkit_devices.call import CallAudioBackend, _Monitor

from roomkit_assistant.live_playback import LivePlayback

logger = logging.getLogger(__name__)


class _LiveMonitor(_Monitor):
    """roomkit-devices 0.1.0 has no public monitor playback notification."""

    def __init__(self, device: Any, rate: int, playback: LivePlayback) -> None:
        self.playback = playback
        super().__init__(device, rate)

    def _play(self, out: Any, frames: int, time: Any, status: Any) -> None:
        super()._play(out, frames, time, status)
        self.playback.output(out, time.outputBufferDacTime - time.currentTime, frames / self._rate)


class LiveCallBackend(CallAudioBackend):
    def __init__(
        self, *, playback: LivePlayback, pause_on_playback: bool, monitor: Any, **kwargs: Any
    ) -> None:
        super().__init__(monitor=False, **kwargs)
        self.playback = playback
        self._pause_on_voice = pause_on_playback
        self._live_output = monitor

    def _open_devices(self, session: VoiceSession) -> None:
        super()._open_devices(session)
        try:
            self._monitor = _LiveMonitor(self._live_output, self._output_rate, self.playback)
        except Exception:
            logger.warning(
                "Local call monitor unavailable; following virtual output", exc_info=True
            )

    def _write(self, generation: int, data: bytes, sample_rate: int, channels: int) -> None:
        super()._write(generation, data, sample_rate, channels)
        if (
            self._monitor is None
            and generation == self._generation
            and self.microphone is not None
        ):
            duration = len(data) / (2 * sample_rate * channels)
            self.playback.output(data, self.microphone.queued_ms / 1000 - duration, duration)

    def on_audio_received(self, callback: AudioReceivedCallback) -> None:
        super().on_audio_received(
            self.playback.pause_input(callback) if self._pause_on_voice else callback
        )

    async def disconnect(self, session: VoiceSession) -> None:
        self.playback.close()
        await super().disconnect(session)

    async def close(self) -> None:
        self.playback.close()
        await super().close()
