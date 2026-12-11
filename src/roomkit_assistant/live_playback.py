"""Follow GPT-Live's rendered audio for capture and live captions."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

import numpy as np
from roomkit.voice import AudioFrame, AudioReceivedCallback, VoiceSession

logger = logging.getLogger(__name__)

_CAPTION_STALL_SECONDS = 3.0


def _voiced_samples(pcm: Any) -> int:
    # Count samples above -60 dBFS. This clock survives the device reblocking
    # PCM, padding underruns, and GPT-Live sending silence between replies.
    samples = np.frombuffer(pcm, dtype="<i2")
    return int(np.count_nonzero((samples > 32) | (samples < -32)))


@dataclass
class _Caption:
    samples: int
    show: Callable[[], None]
    arrived: float
    starts_turn: bool


class LivePlayback:
    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()
        self._received = self._played = self._previous_turn = 0
        self._quiet_until = 0.0
        self._starts_turn = True
        self._fallback_at = 0.0
        self._captions: deque[_Caption] = deque()
        self._fallback: asyncio.TimerHandle | None = None
        self._closed = False

    def start_reply(self, _session: Any) -> None:
        self._previous_turn = self._received
        self._starts_turn = True

    def received(self, _session: Any, pcm: bytes) -> None:
        self._received += _voiced_samples(pcm)

    def output(self, pcm: Any, delay: float, duration: float) -> None:
        """Called on the output thread, with the time until the DAC plays this block."""
        samples = _voiced_samples(pcm)
        if samples and not self._closed:
            at = self.loop.time() + max(0.0, delay)
            self.loop.call_soon_threadsafe(self._schedule_output, at, duration, samples)

    def _schedule_output(self, at: float, duration: float, samples: int) -> None:
        if self._closed:
            return
        if at <= self.loop.time():
            self._playing(at + duration, samples)
        else:
            self.loop.call_at(at, self._playing, at + duration, samples)

    def _playing(self, end: float, samples: int) -> None:
        if self._closed:
            return
        # Give the microphone a short acoustic tail after the last audible block.
        self._quiet_until = max(self._quiet_until, end + 0.18)
        self._played = min(self._received, self._played + samples)
        while self._captions and self._captions[0].samples <= self._played:
            caption = self._captions.popleft()
            elapsed = self.loop.time() - caption.arrived
            if caption.starts_turn and elapsed > 0.5:
                logger.info("GPT-Live captions waited %.0f ms for playback", elapsed * 1000)
            caption.show()
        if self._captions:
            self._fallback_at = self.loop.time() + _CAPTION_STALL_SECONDS
        elif self._fallback:
            self._fallback.cancel()
            self._fallback = None

    @property
    def audible(self) -> bool:
        return self.loop.time() < self._quiet_until

    def pause_input(self, callback: AudioReceivedCallback) -> AudioReceivedCallback:
        def receive(session: VoiceSession, frame: AudioFrame) -> Any:
            if self.audible:
                frame = replace(frame, data=bytes(len(frame.data)))
            return callback(session, frame)

        return receive

    def caption(self, show: Callable[[], None]) -> None:
        if self._closed:
            return
        # A transcript can arrive before even the first audio packet of its turn.
        target = max(self._previous_turn + 1, self._received)
        starts_turn, self._starts_turn = self._starts_turn, False
        if self._played >= target and not self._captions:
            show()
        else:
            self._captions.append(_Caption(target, show, self.loop.time(), starts_turn))
            if self._fallback is None:
                self._fallback_at = self.loop.time() + _CAPTION_STALL_SECONDS
                self._fallback = self.loop.call_at(self._fallback_at, self._check_fallback)

    def _check_fallback(self) -> None:
        # Keep a single timer while playback advances. A quiet or failed
        # output still lets the user read the provider's text-only response.
        if self.loop.time() < self._fallback_at:
            self._fallback = self.loop.call_at(self._fallback_at, self._check_fallback)
            return
        self._fallback = None
        # A muted or failed output can discard PCM. Retire those captions'
        # samples so the next reply doesn't wait for audio that never played.
        while self._captions:
            caption = self._captions.popleft()
            self._played = max(self._played, min(caption.samples, self._received))
            caption.show()

    def close(self) -> None:
        self._closed = True
        self._quiet_until = 0.0
        self._captions.clear()
        if self._fallback:
            self._fallback.cancel()
            self._fallback = None
