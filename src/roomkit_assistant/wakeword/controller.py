"""The wake word's lifetime: the shared microphone and the listener on it.

A shared capture source holds the device open for as long as it runs — the
system's microphone indicator stays lit — so it runs only while the wake
word is enabled.  Sessions take their audio from it while it does, which is
what lets them replay the words spoken before they existed; when it does
not, they open the device themselves.

Settings apply as soon as they are saved — enabling, sensitivity, another
phrase, another microphone — and the listener stands down while Settings is
open, so saying the phrase there opens nothing.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Signal

logger = logging.getLogger(__name__)

SourceFactory = Callable[[dict], Any]
ListenerFactory = Callable[[dict, Any], Any]

# A session subscribed to the shared source: stopping it would cut that
# session's microphone mid-call.
_SESSION = "session"
# What build_capture_source opens the device with — the input device, and
# the mode and provider whose session rate the source must match.
_SOURCE_SETTINGS = ("input_device", "conversation_mode", "provider")


class WakeWordNotReadyError(RuntimeError):
    """The wake word is on and something it needs is missing; says what."""


class WakeWordController(QObject):
    """Owns the shared microphone and the listener, and when each runs."""

    detected = Signal(object)  # replay mark on the shared source
    error = Signal(str)

    def __init__(
        self,
        engine: Any,
        *,
        build_source: SourceFactory,
        build_listener: ListenerFactory,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._engine = engine
        self._build_source = build_source
        self._build_listener = build_listener
        self._source: Any = None
        self._source_key: tuple[Any, ...] | None = None
        self._source_running = False
        self._listener: Any = None
        self._suspended_by: set[str] = set()
        self._pending: dict | None = None

    @property
    def listening(self) -> bool:
        return self._listener is not None and self._listener.listening

    @property
    def capturing(self) -> bool:
        """Whether the shared source currently holds the device."""
        return self._source_running

    # -- configuration -------------------------------------------------------

    def apply(self, settings: dict) -> None:
        """Make the wake word match *settings*, at launch or once saved.

        The listener is rebuilt every time — that is what picks up a new
        sensitivity or phrase; the device is reopened only when what it was
        opened with changed.
        """
        if _SESSION in self._suspended_by:
            # The session is subscribed to the source: rebuilding now would
            # cut its microphone mid-call.  Its end applies this.
            self._pending = settings
            return
        self._pending = None
        self._drop_listener()
        if not settings.get("wakeword_enabled", False):
            self._release_source()
            self._engine.keep_ready(None)
            return
        source = self._source_for(settings)
        try:
            listener = self._build_listener(settings, source)
        except WakeWordNotReadyError as exc:
            logger.warning("Wake word enabled but not listening: %s", exc)
            self._release_source()
            self._engine.keep_ready(None)
            self.error.emit(f"The wake word cannot listen yet. {exc} See Settings → Wake Word.")
            return
        if not self._acquire_source():
            # Armed on a source that captures nothing, it would look on and
            # hear nobody; saving Settings tries the device again.
            listener.close()
            self._engine.keep_ready(None)
            return
        self._adopt(listener)
        # The phrase is followed by a request: the session it opens must not
        # make it wait for what can be done from now.
        self._engine.keep_ready(settings)

    def _adopt(self, listener: Any) -> None:
        listener.detected.connect(self.detected)
        listener.error.connect(self.error)
        for reason in self._suspended_by:
            listener.suspend(reason)
        listener.set_enabled(True)
        self._listener = listener

    def _drop_listener(self) -> None:
        if self._listener is not None:
            self._listener.close()
            self._listener = None

    # -- suspensions ---------------------------------------------------------

    def suspend(self, reason: str) -> None:
        """Stand down for *reason* (reference-counted with :meth:`resume`)."""
        self._suspended_by.add(reason)
        if self._listener is not None:
            self._listener.suspend(reason)

    def resume(self, reason: str) -> None:
        self._suspended_by.discard(reason)
        if self._listener is not None:
            self._listener.resume(reason)
        if reason == _SESSION and self._pending is not None:
            self.apply(self._pending)

    # -- the shared device ---------------------------------------------------

    def _source_for(self, settings: dict) -> Any:
        """The source to listen on: the current one, unless its device changed."""
        key = tuple(settings.get(name) for name in _SOURCE_SETTINGS)
        if self._source is not None and key == self._source_key:
            return self._source
        self._close_source()
        self._source = self._build_source(settings)  # built stopped
        self._source_key = key
        return self._source

    def _acquire_source(self) -> bool:
        """Hold the shared device; whether there is audio to listen to."""
        if not self._source_running:
            try:
                self._source.start()
            except Exception as exc:  # a device unplugged since it was chosen
                logger.exception("Wake word: shared microphone failed to open")
                self.error.emit(f"Wake word: the microphone could not be opened ({exc})")
                return False
            self._source_running = True
        self._engine.set_capture_source(self._source)
        return True

    def _release_source(self) -> None:
        """Stop holding the device; sessions open their own from now on."""
        if self._source is None:
            return
        self._engine.set_capture_source(None)
        if self._source_running:
            self._source.stop()
            self._source_running = False
            logger.info("Wake word off — shared microphone released")

    def _close_source(self) -> None:
        if self._source is None:
            return
        self._engine.set_capture_source(None)
        self._source.close()
        self._source = None
        self._source_key = None
        self._source_running = False

    def close(self) -> None:
        """Release everything (application quit)."""
        self._pending = None
        self._drop_listener()
        self._close_source()
        self._engine.keep_ready(None)


# ---------------------------------------------------------------------------
# Factories
# ---------------------------------------------------------------------------


def build_capture_source(settings: dict) -> Any:
    """The shared microphone, stopped: the controller decides when it runs.

    Shared so that a session subscribes to a device already capturing,
    instead of the listener handing it back and the session reopening it —
    a gap of a few hundred milliseconds landing exactly while the user is
    still talking.  The source owns the input format and refuses a
    conflicting one, so it runs at the rate a session in the configured
    mode asks for.
    """
    from roomkit.voice.capture import LocalMicSource

    from roomkit_assistant.engine_audio import session_input_rate

    return LocalMicSource(
        input_device=settings.get("input_device"),
        sample_rate=session_input_rate(settings),
        backlog_seconds=10,
    )


def build_listener(settings: dict, source: Any) -> Any:
    """The listener for the phrases in *settings*, its model not loaded yet.

    Raises :class:`WakeWordNotReadyError` when it cannot run.
    """
    from roomkit_assistant.wakeword.listener import WakeWordListener
    from roomkit_assistant.wakeword.phrase import load_detector, not_ready_reason

    typed = str(settings.get("wakeword_phrases", ""))
    if reason := not_ready_reason(typed):
        raise WakeWordNotReadyError(reason)
    sensitivity = str(settings.get("wakeword_sensitivity", "balanced"))
    return WakeWordListener(source, lambda: load_detector(typed, sensitivity))
