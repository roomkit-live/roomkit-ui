"""Project-scoped, one-time approvals above the composer."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
)
from shiboken6 import isValid

from roomkit_assistant.acp_projects import action_summary
from roomkit_assistant.theme_live import themed_style

if TYPE_CHECKING:
    from roomkit_assistant.acp_agents import ACPPermission


class _PermissionCard(QFrame):
    def __init__(self, request: ACPPermission) -> None:
        super().__init__()
        self.request = request
        self.setObjectName("agentApproval")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(5)
        action = action_summary(request.tool, request.arguments)
        title = QLabel(f"Allow {request.project.name} to {action}?")
        title.setObjectName("approvalTitle")
        title.setTextFormat(Qt.PlainText)
        title.setWordWrap(True)
        layout.addWidget(title)
        if request.task:
            instruction = " ".join(request.task.instruction.split())
            context = QLabel(instruction if len(instruction) <= 100 else instruction[:99] + "…")
            context.setTextFormat(Qt.PlainText)
            context.setWordWrap(True)
            context.setToolTip(request.task.instruction)
            layout.addWidget(context)

        details = QPlainTextEdit()
        details.setAccessibleName("Exact action and working folder")
        details.setReadOnly(True)
        details.setMaximumHeight(108)
        details.setPlainText(
            f"{request.project.label}\n{request.project.folder}\n{request.tool}\n"
            + json.dumps(request.arguments, ensure_ascii=False, indent=2)
        )
        layout.addWidget(details)
        details.hide()
        actions = QHBoxLayout()
        toggle = QPushButton("Show details")
        toggle.setObjectName("approvalDetails")
        self.setFocusProxy(toggle)
        toggle.setCheckable(True)
        toggle.toggled.connect(details.setVisible)
        toggle.toggled.connect(
            lambda open_: toggle.setText("Hide details" if open_ else "Show details")
        )
        actions.addWidget(toggle)
        actions.addStretch()
        for label, approved in (("Deny", False), ("Allow once", True)):
            button = QPushButton(label)
            if approved:
                button.setObjectName("allowOnce")
            button.clicked.connect(lambda _checked=False, value=approved: request.answer(value))
            actions.addWidget(button)
        layout.addLayout(actions)
        themed_style(
            self,
            lambda c: (
                f"QFrame#agentApproval {{ background: {c['BG_SECONDARY']}; border-radius: 12px; }}"
                f"QLabel {{ background: transparent; color: {c['TEXT_PRIMARY']}; }}"
                "QLabel#approvalTitle { font-size: 14px; font-weight: 600; }"
                "QPushButton#approvalDetails { background: transparent;"
                f" color: {c['ACCENT_BRAND']}; }}"
                f"QPushButton#allowOnce {{ background: {c['ACCENT_BRAND']};"
                f" color: {c['BG_PRIMARY']}; }}"
                f"QPushButton:focus {{ border: 1px solid {c['TEXT_PRIMARY']}; }}"
            ),
        )


class ACPPermissions(QStackedWidget):
    changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setContentsMargins(12, 3, 12, 4)
        self.hide()

    def for_task(self, task_id: str) -> _PermissionCard | None:
        for index in range(self.count()):
            card = self.widget(index)
            if (
                isinstance(card, _PermissionCard)
                and card.request.task
                and card.request.task.id == task_id
                and not card.request.future.done()
            ):
                return card
        return None

    def ask(self, request: ACPPermission) -> None:
        if request.future.done():
            return
        card = _PermissionCard(request)
        self.addWidget(card)
        self.show()
        self.changed.emit()

        def remove(_future: object) -> None:
            if isValid(card):
                self.removeWidget(card)
                card.deleteLater()
                self.setVisible(bool(self.count()))
                self.changed.emit()

        request.future.add_done_callback(remove)
