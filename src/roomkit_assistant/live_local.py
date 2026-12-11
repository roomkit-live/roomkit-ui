"""Track GPT-Live playback on the local speaker using RoomKit's device callback."""

from __future__ import annotations

from typing import Any

from roomkit.voice import AudioFrame, AudioReceivedCallback, VoiceSession
from roomkit.voice.backends import LocalAudioBackend

from roomkit_assistant.live_playback import LivePlayback


class LiveLocalBackend(LocalAudioBackend):
    def __init__(self, *, playback: LivePlayback, pause_on_playback: bool, **kwargs: Any) -> None:
        # The stream includes silence while the user is speaking. Gate capture on
        # audible playback, independently of whether the transport has queued bytes.
        super().__init__(mute_mic_during_playback=False, **kwargs)
        self.playback = playback
        self._pause_on_voice = pause_on_playback
        self.on_audio_played(self._played)

    def _played(self, _session: VoiceSession, frame: AudioFrame) -> None:
        duration = len(frame.data) / (frame.sample_rate * frame.sample_width * frame.channels)
        self.playback.output(frame.data, 0.0, duration)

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
