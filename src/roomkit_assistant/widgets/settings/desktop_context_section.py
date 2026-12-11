"""Consent and exact allowlists for the conversation's macOS desktop context."""

from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLineEdit, QWidget

from roomkit_assistant import desktop_context as desktop
from roomkit_assistant.widgets.settings.controls import (
    FeedbackLabel,
    SettingsForm,
    SettingsSection,
    SettingsToggle,
    label,
)


class DesktopContextSection(SettingsSection):
    def __init__(self, settings: dict) -> None:
        super().__init__(
            "Desktop context · macOS",
            "Share selected apps and sites with your conversation model, including cloud "
            "models. Starts with Live or the first text message and stays on between turns. "
            "Click Stop desktop sharing to end access for this session. Off in joined calls.",
        )
        self.sharing = SettingsToggle(
            "Share desktop context", settings.get(desktop.ENABLED) is True
        )
        self.sharing.setEnabled(desktop.SUPPORTED)
        self.add_row(
            "Share desktop context",
            "Only the foreground app, optional site and last shared keyboard activity "
            "within two minutes. No screenshots, window titles or typed text.",
            self.sharing,
        )
        self.apps = QLineEdit(str(settings.get(desktop.APPLICATIONS) or ""))
        self.apps.setPlaceholderText("com.googlecode.iterm2, com.google.Chrome")
        self.apps.setAccessibleName("Application bundle IDs")
        self.add_app = QComboBox()
        self.add_app.setAccessibleName("Add an application to share")
        self.add_app.addItem("Add an app…")
        for name, identifier in (desktop.TERMINALS | desktop.BROWSERS).items():
            self.add_app.addItem(name, identifier)
        fields = QWidget()
        row = QHBoxLayout(fields)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.apps, 1)
        row.addWidget(self.add_app)
        lists = QWidget()
        form = SettingsForm(lists)
        form.setContentsMargins(20, 18, 20, 18)
        form.addRow(label("Apps · comma-separated bundle IDs", "settingsRowTitle"), fields)
        self.domains = QLineEdit(str(settings.get(desktop.DOMAINS) or ""))
        self.domains.setPlaceholderText("google.com, www.google.com")
        self.domains.setAccessibleName("Shared sites")
        form.addRow(label("Sites · optional exact hostnames", "settingsRowTitle"), self.domains)
        form.addWidget(
            label(
                "Separate sites with commas. Chrome, Chromium, Edge and Brave may ask "
                "for Automation permission. Leave blank to skip site checks.",
                "settingsHint",
            )
        )
        self.add_widget(lists)
        self.feedback = FeedbackLabel()
        form.addWidget(self.feedback)
        self.terminal = SettingsToggle(
            "Terminal keyboard activity", settings.get(desktop.TERMINAL_KEYS) is True
        )
        self.browser = SettingsToggle(
            "Browser keyboard activity", settings.get(desktop.BROWSER_KEYS) is True
        )
        self.add_row(
            "Terminal keyboard activity",
            "Only in selected terminals from the app list.",
            self.terminal,
        )
        self.add_row(
            "Browser keyboard activity",
            "Only while a shared site is visible in a selected browser. Includes activity "
            "in the address bar. The field is unknown.",
            self.browser,
        )
        self.add_app.activated.connect(self._add)
        self.sharing.toggled.connect(self._refresh)
        self.apps.textChanged.connect(self._refresh)
        self.domains.textChanged.connect(self._refresh)
        self.browser.toggled.connect(self._refresh)
        self._refresh()

    def _add(self, index: int) -> None:
        identifier = self.add_app.itemData(index)
        self.add_app.setCurrentIndex(0)
        apps = desktop.Sharing.read(self.get_settings()).applications
        if identifier and identifier not in apps:
            self.apps.setText(", ".join([*apps, identifier]))

    def _refresh(self) -> None:
        active = desktop.SUPPORTED and self.sharing.isChecked()
        for widget in (self.apps, self.add_app, self.domains, self.terminal, self.browser):
            widget.setEnabled(active)
        problem = desktop.Sharing.read(self.get_settings()).problem() if active else ""
        self.feedback.set_status(f"Sharing is off. {problem}" if problem else "", "error")

    def get_settings(self) -> dict:
        return {
            desktop.ENABLED: self.sharing.isChecked(),
            desktop.APPLICATIONS: self.apps.text().strip(),
            desktop.DOMAINS: self.domains.text().strip(),
            desktop.TERMINAL_KEYS: self.terminal.isChecked(),
            desktop.BROWSER_KEYS: self.browser.isChecked(),
        }
