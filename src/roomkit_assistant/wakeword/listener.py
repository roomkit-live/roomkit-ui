"""Hear the phrase on the shared microphone, hand back a replay mark.

roomkit recognizes the phrase; this decides when it listens.  It stands down
while a session runs and while dictation records: the assistant's own voice
comes back through the microphone, and a listener left armed wakes on it.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, Signal

if TYPE_CHECKING:
    from roomkit.voice import WakeWordDetector

logger = logging.getLogger(__name__)


class WakeWordListener(QObject):
    """Listens for the wake phrase whenever nothing else needs the mic."""

    detected = Signal(object)  # where the phrase begins in the source's backlog
    error = Signal(str)

    def __init__(
        self,
        source: Any,
        load_detector: Callable[[], WakeWordDetector],
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._source = source
        self._load_detector = load_detector
        self._loading: asyncio.Future[WakeWordDetector] | None = None
        self._task: asyncio.Task[None] | None = None
        self._enabled = False
        self._suspended_by: set[str] = set()

    @property
    def listening(self) -> bool:
        return self._task is not None

    def set_enabled(self, enabled: bool) -> None:
        """Turn the wake word on or off, as the user configured it."""
        self._enabled = enabled
        self._apply()

    def suspend(self, reason: str) -> None:
        """Stand down for *reason* (a session started, dictation began…)."""
        self._suspended_by.add(reason)
        self._apply()

    def resume(self, reason: str) -> None:
        """Undo :meth:`suspend` for *reason*; listening resumes when none remains."""
        self._suspended_by.discard(reason)
        self._apply()

    def close(self) -> None:
        self.set_enabled(False)

    def _apply(self) -> None:
        should_listen = self._enabled and not self._suspended_by
        if should_listen and self._task is None:
            # The app arms it before its loop runs: create_task needs no running one.
            self._task = asyncio.get_event_loop().create_task(self._listen())
        elif not should_listen and self._task is not None:
            self._task.cancel()
            self._task = None
            logger.info(
                "Wake word stood down (%s)", ", ".join(sorted(self._suspended_by)) or "disabled"
            )

    async def _listen(self) -> None:
        from roomkit.voice import WakeWordListener as PhraseListener

        try:
            detector = await self._detector()
            logger.info("Wake word listening")
            wake = await PhraseListener(self._source, detector).listen()
        except Exception as exc:
            logger.exception("The wake word stopped listening")
            self._task = None
            self.error.emit(f"The wake word stopped listening: {exc}")
            return
        logger.info("Wake word detected (confidence %.2f)", wake.confidence or 0.0)
        # Stand down before the session opens: from here the microphone is
        # the session's business, and the assistant is about to speak.
        self._task = None
        self.suspend("session")
        self.detected.emit(wake.mark)

    async def _detector(self) -> WakeWordDetector:
        """The recognizer, loaded once, off the Qt thread."""
        if self._loading is None:
            self._loading = asyncio.ensure_future(asyncio.to_thread(self._load_detector))
        try:
            # Shielded: standing down meanwhile must not load the model again.
            return await asyncio.shield(self._loading)
        except Exception:
            self._loading = None  # the next time it is armed tries again
            raise
