"""A coding agent's final result in the conversation transcript."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout

from roomkit_assistant.acp_adapters import AGENTS
from roomkit_assistant.icons import svg_icon
from roomkit_assistant.theme import CHAT_FONT_SIZE_PX, colors
from roomkit_assistant.theme_live import bind_theme, themed_style
from roomkit_assistant.widgets.chat_bubble import ChatBubble
from roomkit_assistant.widgets.tool_activity import ElidedLabel

_STATES = {
    "completed": ("Task completed", "check", "ACCENT_GREEN"),
    "failed": ("Task failed", "x-mark", "ACCENT_RED"),
    "cancelled": ("Task cancelled", "stop", "TEXT_SECONDARY"),
}


@dataclass(frozen=True)
class AgentResult:
    project: str
    status: str
    output: str

    def message(self) -> dict:
        header = f"{self.project} — {self.status}"
        return {
            "kind": "message",
            "role": "assistant",
            "text": f"{header}\n\n{self.output}" if self.output else header,
            "agent_project": self.project,
            "task_status": self.status,
        }

    @classmethod
    def from_message(cls, entry: dict) -> AgentResult | None:
        if entry.get("role") != "assistant" or entry.get("images"):
            return None
        text = entry["text"]
        project, status = entry.get("agent_project"), entry.get("task_status")
        if project is None and status is None:
            # Earlier snapshots kept only the exact generated heading and body.
            header = text.partition("\n\n")[0]
            project, _, status = header.rpartition(" — ")
            prefixes = tuple(f"{name} · " for name, _ in AGENTS.values())
            if "\n" in header or not project.startswith(prefixes) or status not in _STATES:
                return None
        if not isinstance(project, str) or not isinstance(status, str):
            return None
        header = f"{project} — {status}"
        if text == header:
            return cls(project, status, "")
        if text.startswith(header + "\n\n"):
            return cls(project, status, text[len(header) + 2 :])
        return None


class AgentResultBubble(ChatBubble):
    def __init__(self, result: AgentResult) -> None:
        super().__init__(result.output)
        self.result = result
        title, symbol, color = _STATES.get(
            result.status, (result.status.capitalize(), "information-circle", "TEXT_SECONDARY")
        )
        self.setAccessibleName(f"{title} · {result.project}")
        header = QHBoxLayout()
        header.setSpacing(7)
        header.setContentsMargins(0, 0, 0, 7 if result.output else 0)
        mark = QLabel()
        mark.setFixedSize(22, 22)
        mark.setAlignment(Qt.AlignCenter)
        heading = QLabel(title)
        heading.setTextFormat(Qt.PlainText)
        source = ElidedLabel(result.project, self._bubble)
        source.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        source.setAccessibleName(result.project)
        header.addWidget(mark)
        header.addWidget(heading)
        header.addWidget(source, 1)
        layout = self._bubble.layout()
        assert isinstance(layout, QVBoxLayout)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.insertLayout(0, header)
        self._label.setVisible(bool(result.output))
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
        themed_style(
            self._label,
            lambda c: f"color: {c['BUBBLE_AI_TEXT']}; font-size: {CHAT_FONT_SIZE_PX}px;",
        )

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
        self._label.setVisible(bool(self.result.output))
