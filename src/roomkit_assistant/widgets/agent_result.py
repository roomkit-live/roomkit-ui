"""A coding agent's final result in the conversation transcript."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout

from roomkit_assistant.acp_result import AgentResult
from roomkit_assistant.icons import svg_icon
from roomkit_assistant.theme import colors
from roomkit_assistant.theme_live import bind_theme, themed_style
from roomkit_assistant.widgets.chat_bubble import ChatBubble
from roomkit_assistant.widgets.tool_activity import ElidedLabel

_STATES = {
    "completed": ("Task completed", "check", "ACCENT_GREEN"),
    "failed": ("Task failed", "x-mark", "ACCENT_RED"),
    "cancelled": ("Task cancelled", "stop", "TEXT_SECONDARY"),
}


class AgentResultBubble(ChatBubble):
    def __init__(self, result: AgentResult) -> None:
        super().__init__("")
        self.result = result
        title, symbol, color = _STATES.get(
            result.status, (result.status.capitalize(), "information-circle", "TEXT_SECONDARY")
        )
        self.setAccessibleName(f"{title} · {result.project_name}")
        header = QHBoxLayout()
        header.setSpacing(7)
        header.setContentsMargins(0, 0, 0, 0)
        mark = QLabel()
        mark.setFixedSize(22, 22)
        mark.setAlignment(Qt.AlignCenter)
        heading = QLabel(title)
        heading.setTextFormat(Qt.PlainText)
        source = ElidedLabel(result.project_name, self._bubble)
        source.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        source.setAccessibleName(result.project_name)
        header.addWidget(mark)
        header.addWidget(heading)
        header.addWidget(source, 1)
        layout = self._bubble.layout()
        assert isinstance(layout, QVBoxLayout)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.insertLayout(0, header)
        self._label.hide()
        themed_style(
            self._bubble,
            lambda c: (
                f"QFrame#bubbleFrame {{ background: {c['BG_SECONDARY']}; "
                f"border: 1px solid {c['BG_TERTIARY']}; border-radius: 12px; }}"
            ),
        )
        themed_style(
            heading, lambda c: f"color: {c['TEXT_PRIMARY']}; font-size: 13px; font-weight: 600;"
        )
        themed_style(source, lambda c: f"color: {c['TEXT_SECONDARY']}; font-size: 12px;")

        def paint_mark() -> None:
            ink = QColor(colors()[color])
            mark.setPixmap(svg_icon(symbol, ink.name(), 16).pixmap(16, 16))
            mark.setStyleSheet(
                f"background: rgba({ink.red()}, {ink.green()}, {ink.blue()}, 26);"
                "border-radius: 11px;"
            )

        bind_theme(mark, paint_mark)

    def snapshot(self) -> dict:
        return {**super().snapshot(), **self.result.message()}

    def restore(self, entry: dict) -> None:
        super().restore(entry)
        self._label.hide()
