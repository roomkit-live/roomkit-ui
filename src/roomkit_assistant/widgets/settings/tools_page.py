"""Integrations → Tools: the app's own tools, each with its switch (all on by
default), the folders the file tools reach, the desktop events a live session
hears of and the web search's service.

The list is ``tool_catalog.CATALOG``; MCP servers and CLI tools keep their own
switches on their tabs.  A tool this computer cannot serve (a desktop without a
window list, image generation without a provider) is never offered, whatever
its switch says.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from roomkit_assistant import desktop_events, file_tools, tool_catalog, web_tools
from roomkit_assistant.widgets.settings.controls import (
    SettingRow,
    SettingsSection,
    SettingsToggle,
    label,
)
from roomkit_assistant.widgets.settings.desktop_context_section import DesktopContextSection

_GROUP_HINTS = {
    "Information": "",
    "Conversation": "Hanging up, the assistant's manner and the names of the voices it hears.",
    "Memory": "Offered while conversation memory is on (Privacy).",
    "Images": "Offered once the Images tab names a provider that can run.",
    "Desktop": "What the assistant does beside you on this computer.",
    "Files": "Only in the folders below; nothing elsewhere is read.",
    "Web": "Background tasks get these too, to look things up while you talk.",
}


class ToolsPage(QWidget):
    def __init__(self, settings: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(24)
        layout.addWidget(
            label(
                "Turn off what the assistant should not use in a conversation. A tool "
                "this computer cannot serve is never offered.",
                "settingsHint",
            )
        )
        off = tool_catalog.disabled_tools(settings)
        # Names this catalogue does not know (an older or newer release) stay off.
        self._unknown_off = off - {entry.name for entry in tool_catalog.CATALOG}
        self.toggles: dict[str, SettingsToggle] = {}
        self.first_toggle: SettingsToggle | None = None
        for group in tool_catalog.GROUPS:
            section = SettingsSection(group, _GROUP_HINTS.get(group, ""))
            for entry in (e for e in tool_catalog.CATALOG if e.group == group):
                toggle = SettingsToggle(entry.label, entry.name not in off)
                toggle.setObjectName(f"tool_{entry.name}")
                self.toggles[entry.name] = toggle
                self.first_toggle = self.first_toggle or toggle
                section.add_row(entry.label, f"{entry.description} · {entry.name}", toggle)
            layout.addWidget(section)
            if group == "Desktop":
                self.desktop_context = DesktopContextSection(settings)
                layout.addWidget(self.desktop_context)
            elif group == "Files":
                layout.addWidget(self._folders_section(settings))
                layout.addWidget(self._events_section(settings))
            elif group == "Web":
                self._add_search_rows(section, settings)

    # -- Folders -------------------------------------------------------------

    def _folders_section(self, settings: dict) -> SettingsSection:
        self._folders_were_default = not settings.get(file_tools.SETTING)
        self.folders = file_tools.chosen_folders(settings)
        self.folder_section = SettingsSection(
            "Folders",
            "The file tools reach these folders and what they hold, nothing else.",
        )
        self._folder_rows = QWidget()
        self._folder_rows_layout = QVBoxLayout(self._folder_rows)
        self._folder_rows_layout.setContentsMargins(0, 0, 0, 0)
        self._folder_rows_layout.setSpacing(0)
        self.folder_section.add_widget(self._folder_rows)
        self.add_folder = QPushButton("Add…")
        self.add_folder.setCursor(Qt.PointingHandCursor)
        self.add_folder.clicked.connect(self._browse)
        self.folder_section.add_row(
            "Add a folder", "Downloads, Desktop and Documents by default.", self.add_folder
        )
        self._show_folders()
        return self.folder_section

    def _show_folders(self) -> None:
        while self._folder_rows_layout.count():
            item = self._folder_rows_layout.takeAt(0)
            row = item.widget() if item is not None else None
            if row is not None:
                row.deleteLater()
        if not self.folders:
            self._folder_rows_layout.addWidget(
                SettingRow("No folder", "The file tools are not offered.", QWidget())
            )
        for index, folder in enumerate(self.folders):
            if index:
                separator = QFrame()
                separator.setObjectName("settingsSeparator")
                separator.setFixedHeight(1)
                self._folder_rows_layout.addWidget(separator)
            remove = QPushButton("Remove")
            remove.setCursor(Qt.PointingHandCursor)
            remove.clicked.connect(lambda _checked=False, f=folder: self._remove(f))
            self._folder_rows_layout.addWidget(SettingRow(str(folder), "", remove))

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Folder the assistant may use", "")
        if folder and Path(folder) not in self.folders:
            self.folders.append(Path(folder))
            self._folders_were_default = False
            self._show_folders()

    def _remove(self, folder: Path) -> None:
        self.folders = [f for f in self.folders if f != folder]
        self._folders_were_default = False
        self._show_folders()

    # -- Desktop events ------------------------------------------------------

    def _events_section(self, settings: dict) -> SettingsSection:
        section = SettingsSection(
            "Desktop events",
            "During a live voice session the assistant hears of these, says what "
            "matters once it has finished speaking, and acts only on your yes.",
        )
        self.downloads_events = SettingsToggle(
            "Finished downloads", bool(settings.get(desktop_events.DOWNLOADS_SETTING))
        )
        self.downloads_events.setObjectName("desktop_events_downloads")
        section.add_row(
            "Finished downloads",
            "Each file that finishes downloading in the folder below, with where it is.",
            self.downloads_events,
        )
        self._downloads_folder = str(settings.get(desktop_events.DOWNLOADS_FOLDER_SETTING) or "")
        self._events_folder = str(settings.get(desktop_events.FOLDER_SETTING) or "")
        self._event_rows = QWidget()
        self._event_rows_layout = QVBoxLayout(self._event_rows)
        self._event_rows_layout.setContentsMargins(0, 0, 0, 0)
        self._event_rows_layout.setSpacing(0)
        section.add_widget(self._event_rows)
        self._show_event_folders()
        return section

    def _show_event_folders(self) -> None:
        while self._event_rows_layout.count():
            item = self._event_rows_layout.takeAt(0)
            row = item.widget() if item is not None else None
            if row is not None:
                row.deleteLater()
        downloads = self._downloads_folder or str(desktop_events.default_downloads() or "")
        self.change_downloads = QPushButton("Change…")
        self.change_downloads.setCursor(Qt.PointingHandCursor)
        self.change_downloads.clicked.connect(self._choose_downloads)
        self._event_rows_layout.addWidget(
            SettingRow("Downloads folder", downloads or "None found.", self.change_downloads)
        )
        separator = QFrame()
        separator.setObjectName("settingsSeparator")
        separator.setFixedHeight(1)
        self._event_rows_layout.addWidget(separator)
        what = (
            "A file dropped there reaches the assistant; a name starting urgent- "
            "or fyi- sets its priority."
        )
        self.events_folder_button = QPushButton("Remove" if self._events_folder else "Choose…")
        self.events_folder_button.setCursor(Qt.PointingHandCursor)
        self.events_folder_button.clicked.connect(self._choose_events_folder)
        self._event_rows_layout.addWidget(
            SettingRow(
                "Event folder",
                f"{self._events_folder}. {what}" if self._events_folder else f"None. {what}",
                self.events_folder_button,
            )
        )

    def _choose_downloads(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Folder downloads finish in", "")
        if folder:
            self._downloads_folder = folder
            self._show_event_folders()

    def _choose_events_folder(self) -> None:
        if self._events_folder:
            self._events_folder = ""
        else:
            folder = QFileDialog.getExistingDirectory(self, "Folder of desktop events", "")
            if not folder:
                return
            self._events_folder = folder
        self._show_event_folders()

    # -- Web search ----------------------------------------------------------

    def _add_search_rows(self, section: SettingsSection, settings: dict) -> None:
        self.search_provider = QComboBox()
        for value, title in web_tools.SEARCH_PROVIDERS:
            self.search_provider.addItem(title, value)
        saved = settings.get(web_tools.PROVIDER_SETTING) or "exa"
        self.search_provider.setCurrentIndex(max(self.search_provider.findData(saved), 0))
        section.add_row(
            "Search with",
            "Exa needs no account: your searches go to Exa. OpenAI uses the key of "
            "Providers and bills it.",
            self.search_provider,
        )
        self.search_model = QLineEdit(str(settings.get(web_tools.MODEL_SETTING) or ""))
        self.search_model.setPlaceholderText(str(settings.get("vc_openai_model") or ""))
        section.add_row(
            "OpenAI model",
            "One that supports OpenAI's web search; empty for the conversation's OpenAI model.",
            self.search_model,
        )
        self.search_provider.currentIndexChanged.connect(self._update_search)
        self._update_search()

    def _update_search(self) -> None:
        self.search_model.setEnabled(self.search_provider.currentData() == "openai")

    # -- Settings ------------------------------------------------------------

    def get_settings(self) -> dict:
        off = {name for name, toggle in self.toggles.items() if not toggle.isChecked()}
        return {
            tool_catalog.SETTING: tool_catalog.stored(off | self._unknown_off),
            # Untouched defaults stay empty: they follow the desktop's folders.
            file_tools.SETTING: (
                "" if self._folders_were_default else file_tools.stored(self.folders)
            ),
            **self.desktop_context.get_settings(),
            desktop_events.DOWNLOADS_SETTING: self.downloads_events.isChecked(),
            desktop_events.DOWNLOADS_FOLDER_SETTING: self._downloads_folder,
            desktop_events.FOLDER_SETTING: self._events_folder,
            web_tools.PROVIDER_SETTING: self.search_provider.currentData() or "exa",
            web_tools.MODEL_SETTING: self.search_model.text().strip(),
        }
