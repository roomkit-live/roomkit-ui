"""Wake phrases, the model that hears it, and quiet-conversation preferences."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import QComboBox, QLineEdit, QSpinBox, QWidget

from roomkit_assistant.wakeword.phrase import not_ready_reason, phrase_error, split_phrases
from roomkit_assistant.widgets.install_offer import InstallOffer
from roomkit_assistant.widgets.settings.controls import (
    FeedbackLabel,
    SettingsSection,
    SettingsToggle,
    label,
    navigation_link,
    page_layout,
)
from roomkit_assistant.widgets.settings.model_jobs import model_downloads
from roomkit_assistant.widgets.settings.model_library import wakeword_model
from roomkit_assistant.widgets.settings.models_widgets import _ModelRow

_SENSITIVITY = (
    ("Cautious", "cautious", "Fewer accidental activations; you may need to repeat the phrase."),
    ("Balanced", "balanced", "A balance between recognition and accidental activations."),
    (
        "Responsive",
        "responsive",
        "Recognizes more variations; similar sounds may also activate it.",
    ),
)


class _WakeWordPage(QWidget):
    navigate_requested = Signal(str)

    def __init__(self, settings: dict, parent=None) -> None:
        super().__init__(parent)
        self._runner = model_downloads()
        layout = page_layout(
            self,
            "Wake Word",
            "Start a conversation with a phrase you type. Detection runs on this device.",
        )
        phrase = SettingsSection("Your wake phrases")
        self._phrases = QLineEdit(str(settings.get("wakeword_phrases", "")))
        self._phrases.setPlaceholderText("Hey Marcel, OK Marcel")
        self._phrases.setMinimumWidth(220)
        phrase.add_row(
            "Wake phrases",
            "In French, two words or more each. Separate them with commas.",
            self._phrases,
        )
        self._status = FeedbackLabel()
        self._status.setContentsMargins(20, 0, 20, 16)
        phrase.content.addWidget(self._status)
        layout.addWidget(phrase)

        model = SettingsSection("Local model")
        self.component_offer = InstallOffer("wakeword")
        self.component_offer.installed.connect(self.refresh)
        model.content.addWidget(self.component_offer)
        self._model_row = _ModelRow(wakeword_model(), allow_delete=False)
        self._model_row.action_btn.clicked.connect(
            lambda: self._runner.start(self._model_row.model)
        )
        model.content.addWidget(self._model_row)
        layout.addWidget(model)
        self.models_link = navigation_link("Manage files in Models & components →")
        self.models_link.clicked.connect(lambda: self.navigate_requested.emit("models"))
        layout.addWidget(self.models_link, 0, Qt.AlignLeft)

        activation = SettingsSection("Hands-free activation")
        self._enabled = SettingsToggle(
            "Listen for the wake word", bool(settings.get("wakeword_enabled", False))
        )
        activation.add_row(
            "Listen for the wake word",
            "Listening resumes after Settings closes. "
            "It pauses during conversations and dictation.",
            self._enabled,
        )
        self._sensitivity = QComboBox()
        for title, value, _description in _SENSITIVITY:
            self._sensitivity.addItem(title, value)
        index = self._sensitivity.findData(settings.get("wakeword_sensitivity", "balanced"))
        self._sensitivity.setCurrentIndex(index if index >= 0 else 1)
        activation.add_row(
            "Sensitivity", "How closely speech must match your phrase.", self._sensitivity
        )
        self._sensitivity_hint = label("", "settingsHint")
        self._sensitivity_hint.setContentsMargins(18, 0, 18, 16)
        activation.content.addWidget(self._sensitivity_hint)
        self._sensitivity.currentIndexChanged.connect(self._update_sensitivity)
        self._update_sensitivity()
        layout.addWidget(activation)

        hangup = SettingsSection(
            "End quiet conversations",
            "Only for conversations the wake phrase opens. One you start yourself stays "
            "open until you end it.",
        )
        self._hangup_enabled = SettingsToggle(
            "Automatic hangup", bool(settings.get("idle_hangup_enabled", False))
        )
        hangup.add_row(
            "Automatic hangup",
            "End a quiet session when neither the assistant nor a tool is working, then "
            "listen for the wake phrase again.",
            self._hangup_enabled,
        )
        self._hangup_seconds = QSpinBox()
        self._hangup_seconds.setRange(5, 300)
        self._hangup_seconds.setSuffix(" s")
        self._hangup_seconds.setValue(int(settings.get("idle_hangup_seconds", 15) or 15))
        self._hangup_seconds.setEnabled(self._hangup_enabled.isChecked())
        self._hangup_enabled.toggled.connect(self._hangup_seconds.setEnabled)
        hangup.add_row(
            "Quiet period", "Wait this long before ending the session.", self._hangup_seconds
        )
        layout.addWidget(hangup)
        layout.addStretch()
        self._phrases.textChanged.connect(self.refresh)
        self._enabled.toggled.connect(self.refresh)
        self._runner.changed.connect(self._download_changed)
        self.refresh()

    @Slot()
    def refresh(self) -> None:
        typed = self._phrases.text()
        missing = not_ready_reason(typed)
        download = self._runner.states.get(self._model_row.model.id)
        # A missing file must not erase the stored choice, or prevent switching it off.
        self._enabled.setEnabled(missing is None or self._enabled.isChecked())
        if missing is None:
            ready = "Ready." if self._enabled.isChecked() else "Ready: switch listening on below."
            self._status.set_status(ready, "success")
        elif phrase_error(typed):
            self._status.set_status(missing, "error" if typed.strip() else "neutral")
        elif download is not None and download.phase != "error":
            self._status.set_status("The model is downloading. It goes on if you close Settings.")
        else:
            self._status.set_status(missing)
        self._model_row.refresh(download)
        self.component_offer.set_feature("wakeword")

    @Slot(str)
    def _download_changed(self, model_id: str) -> None:
        if model_id == self._model_row.model.id:
            self.refresh()

    def _update_sensitivity(self) -> None:
        self._sensitivity_hint.setText(_SENSITIVITY[self._sensitivity.currentIndex()][2])

    def get_settings(self) -> dict:
        return {
            "wakeword_enabled": self._enabled.isChecked(),
            "wakeword_phrases": ", ".join(split_phrases(self._phrases.text())),
            "wakeword_sensitivity": self._sensitivity.currentData(),
            "idle_hangup_enabled": self._hangup_enabled.isChecked(),
            "idle_hangup_seconds": self._hangup_seconds.value(),
        }
