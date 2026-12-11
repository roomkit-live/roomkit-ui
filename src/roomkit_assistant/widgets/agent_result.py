"""A coding agent's final result in the conversation transcript."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from roomkit_assistant.acp_result import AgentResult
from roomkit_assistant.icons import svg_icon
from roomkit_assistant.theme import colors
from roomkit_assistant.theme_live import bind_theme, themed_style
from roomkit_assistant.widgets.chat_bubble import ChatBubble
from roomkit_assistant.widgets.tool_activity import ActivityIcon, ElidedLabel

_STATES = {
    "completed": ("Task completed", "check", "ACCENT_GREEN"),
    "failed": ("Task failed", "x-mark", "ACCENT_RED"),
    "cancelled": ("Task cancelled", "stop", "TEXT_SECONDARY"),
}


class SummaryIndicator(QWidget):
    """Transient feedback above the composer, shared by concurrent summaries in this room."""

    def __init__(self) -> None:
        super().__init__()
        self._preparing: set[str] = set()
        self._awaiting_voice: set[str] = set()
        # A Live provider may accept an instruction without opening a voice turn.
        self._voice_timer = QTimer(self)
        self._voice_timer.setSingleShot(True)
        self._voice_timer.setInterval(30_000)
        self._voice_timer.timeout.connect(self.voice_reply)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 4, 12, 4)
        layout.setSpacing(7)
        layout.addWidget(ActivityIcon(self))
        self.label = QLabel()
        self.label.setWordWrap(True)
        layout.addWidget(self.label, 1)
        themed_style(
            self.label, lambda c: f"color: {c['TEXT_SECONDARY']}; background: transparent;"
        )
        self.hide()

    def update_task(self, task: str, phase: str) -> None:
        if phase == "preparing":
            self._preparing.add(task)
        elif phase == "awaiting_voice":
            if task not in self._preparing:
                return  # The room closed while the provider accepted the instruction.
            self._preparing.remove(task)
            self._awaiting_voice.add(task)
            self._voice_timer.start()
        else:
            self._preparing.discard(task)
            self._awaiting_voice.discard(task)
        self._refresh()

    def voice_audio(self, level: float) -> None:
        if self._awaiting_voice and level > 0:
            self.voice_reply()

    def voice_reply(self) -> None:
        if self._awaiting_voice:
            self._awaiting_voice.clear()
            self._refresh()

    def clear(self) -> None:
        self._preparing.clear()
        self._awaiting_voice.clear()
        self._refresh()

    def _refresh(self) -> None:
        if not self._awaiting_voice:
            self._voice_timer.stop()
        text = (
            "Assistant is preparing your summary…"
            if self._preparing
            else "Waiting for the assistant to speak…"
        )
        self.label.setText(text)
        self.setAccessibleName(text)
        self.setVisible(bool(self._preparing or self._awaiting_voice))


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
