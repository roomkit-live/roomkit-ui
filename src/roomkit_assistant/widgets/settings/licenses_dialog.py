"""The third-party notices: what the app runs on, and each one's terms."""

from __future__ import annotations

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from roomkit_assistant.theme import fixed_font_family
from roomkit_assistant.third_party import Notice
from roomkit_assistant.widgets.settings.controls import label
from roomkit_assistant.widgets.settings.style import settings_stylesheet


class LicensesDialog(QDialog):
    def __init__(self, notices: list[Notice], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._notices = notices
        self.setWindowTitle("Third-party licenses")
        self.setObjectName("settingsPanel")
        self.setStyleSheet(settings_stylesheet(str(QSettings().value("room/theme", "dark"))))
        self.resize(860, 640)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        layout.addWidget(label("Third-party licenses", "settingsSectionTitle"))
        layout.addWidget(
            label(
                "roomkit assistant runs on this software, under its authors' terms.",
                "settingsHint",
            )
        )
        columns = QHBoxLayout()
        self.names = QListWidget()
        self.names.setAccessibleName("Software")
        self.names.setFixedWidth(300)
        self.names.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for notice in notices:
            self.names.addItem(f"{notice.name} {notice.version}".strip())
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setAccessibleName("License")
        self.text.setStyleSheet(f'font-family: "{fixed_font_family()}"; font-size: 12px;')
        columns.addWidget(self.names)
        columns.addWidget(self.text, 1)
        layout.addLayout(columns, 1)
        buttons = QHBoxLayout()
        buttons.addStretch()
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.names.currentRowChanged.connect(self._show)
        self.names.setCurrentRow(0)

    def _show(self, row: int) -> None:
        if 0 <= row < len(self._notices):
            notice = self._notices[row]
            self.text.setPlainText(f"{notice.license}\n\n{notice.text}")
