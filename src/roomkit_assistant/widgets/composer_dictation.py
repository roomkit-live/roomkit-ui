"""Route the shared dictation engine to an editable conversation draft."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Slot

from roomkit_assistant.engine_state import EngineState
from roomkit_assistant.settings import load_settings
from roomkit_assistant.stt_engine import DictationState
from roomkit_assistant.stt_sessions import dictation_unavailable
from roomkit_assistant.text_chat import text_chat_unavailable

if TYPE_CHECKING:
    from roomkit_assistant.widgets.main_window import MainWindow


class ComposerDictation(QObject):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.window = window
        self.engine = window._stt
        self.composer = window._controls
        self._settings_open = False
        # The saved setup, read again when it may have changed: load_settings()
        # asks the OS keyring for every secret, on this thread, and refresh()
        # runs on each state of a session.
        self._settings = load_settings()
        self.composer.dictation_requested.connect(self.toggle)
        self.composer.dictation_cancelled.connect(self.cancel)
        self.composer.draft_cleared.connect(self.cancel)
        self.engine.state_changed.connect(self._state_changed)
        self.engine.draft_ready.connect(self._text_ready)
        self.engine.error_occurred.connect(self._error)
        window._engine.state_changed.connect(self.refresh)
        window.settings_opened.connect(self._open_settings)
        window.settings_saved.connect(self._settings_saved)
        self.refresh()

    @Slot()
    def refresh(self) -> None:
        self.composer.set_dictation_availability(dictation_unavailable(self._settings))
        # Not a closed window: dictation into other apps runs from the tray.
        blocked = (
            self._settings_open
            or self.window._start_pending
            or self.window._engine.state
            not in (EngineState.IDLE, EngineState.ERROR, EngineState.READY)
        )
        self.engine.set_start_blocked(
            "Finish the current activity before starting dictation." if blocked else ""
        )

    @Slot()
    def toggle(self) -> None:
        if self.engine.busy:
            if self.engine.to_input:
                self.engine.toggle_recording()
            return
        self._settings = settings = load_settings()
        self.refresh()
        if reason := text_chat_unavailable(settings) or dictation_unavailable(settings):
            self.composer.show_dictation_error(reason)
            return
        self.engine.start_input()

    @Slot()
    def cancel(self) -> None:
        if self.engine.to_input:
            self.engine.cancel()

    @Slot(object)
    def _state_changed(self, state: DictationState) -> None:
        self.composer.set_dictation_state(state, external=not self.engine.to_input)
        self.window._history.drawer.set_busy(self.window._history.busy)
        if state is DictationState.IDLE and self.engine.to_input and not self.window._closed:
            self.composer.focus_input()

    @Slot(str)
    def _text_ready(self, text: str) -> None:
        if not self.window._closed:
            self.composer.insert_dictation(text)

    @Slot(str)
    def _error(self, message: str) -> None:
        if self.engine.to_input and not self.window._closed:
            self.composer.show_dictation_error(message)

    @Slot()
    def _open_settings(self) -> None:
        self._settings_open = True
        self.refresh()

    @Slot()
    def _settings_saved(self) -> None:
        self._settings_open = False
        self._settings = load_settings()
        self.refresh()
