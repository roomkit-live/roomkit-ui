"""A quiet Live header with session details available on demand."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QSizePolicy,
    QWidget,
)

from roomkit_assistant.icons import svg_icon
from roomkit_assistant.theme import colors
from roomkit_assistant.theme_live import bind_theme, themed_style
from roomkit_assistant.widgets.buttons import KeyboardButton


class SessionInfoBar(QWidget):
    """Conversation navigation and session details, without extra branding."""

    history_requested = Signal()
    details_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setStyleSheet("SessionInfoBar { background: transparent; }")
        header = QHBoxLayout(self)
        header.setContentsMargins(20, 12, 20, 4)
        header.setSpacing(10)
        self._history = KeyboardButton()
        self._history.setFixedSize(40, 40)
        self._history.setIconSize(QSize(20, 20))
        self._history.setAccessibleName("Conversations")
        self._history.setToolTip("Conversations")
        self._history.setCursor(Qt.PointingHandCursor)
        self._history.clicked.connect(self.history_requested.emit)
        themed_style(
            self._history,
            lambda c: (
                "QPushButton { background: transparent; border: 1px solid transparent;"
                " border-radius: 12px; padding: 0; }"
                f"QPushButton:hover {{ background: {c['BG_SECONDARY']}; }}"
                'QPushButton[keyboardFocus="true"] {'
                f" border-color: {c['ACCENT_BRAND']}; }}"
            ),
        )
        header.addWidget(self._history)

        header.addStretch()
        self.stop_sharing = KeyboardButton("Stop desktop sharing")
        self.stop_sharing.setAccessibleName("Stop sharing desktop context")
        self.stop_sharing.setToolTip("Desktop context is shared. Stop for this session.")
        self.stop_sharing.setCursor(Qt.PointingHandCursor)
        self.stop_sharing.hide()
        themed_style(
            self.stop_sharing,
            lambda c: (
                f"QPushButton {{ background: {c['BG_SECONDARY']}; color: {c['TEXT_PRIMARY']};"
                f"border: 1px solid {c['ACCENT_BRAND']};"
                "border-radius: 12px; padding: 7px 12px; }"
                f"QPushButton:hover {{ color: {c['ACCENT_BRAND']}; }}"
            ),
        )
        header.addWidget(self.stop_sharing)
        self._details_button = KeyboardButton()
        self._details_button.setFixedSize(40, 40)
        self._details_button.setIconSize(QSize(20, 20))
        self._details_button.setCursor(Qt.PointingHandCursor)
        self._details_button.setAccessibleName("Session details")
        self._details_button.setToolTip("Session details")
        themed_style(
            self._details_button,
            lambda c: (
                "QPushButton { background: transparent; border: 1px solid transparent;"
                " border-radius: 14px; padding: 0; }"
                f"QPushButton:hover {{ background: {c['BG_SECONDARY']}; }}"
                'QPushButton[keyboardFocus="true"] {'
                f" border-color: {c['ACCENT_BRAND']}; }}"
            ),
        )
        self._details_button.clicked.connect(self.details_requested.emit)
        bind_theme(self, self._refresh_icon)
        header.addWidget(self._details_button)
        self.hide()

    def _refresh_icon(self) -> None:
        self._history.setIcon(svg_icon("sidebar", colors()["TEXT_SECONDARY"], 20))
        self._details_button.setIcon(
            svg_icon("information-circle", colors()["TEXT_SECONDARY"], 20)
        )
