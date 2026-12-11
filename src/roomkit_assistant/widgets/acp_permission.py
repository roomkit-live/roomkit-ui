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
from roomkit_assistant.widgets.tool_activity import ElidedLabel

if TYPE_CHECKING:
    from roomkit_assistant.acp_agents import ACPPermission


class _PermissionCard(QFrame):
    task_requested = Signal(str)

    def __init__(self, request: ACPPermission) -> None:
        super().__init__()
        self.request = request
        self.setObjectName("agentApproval")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(5)
        header = QHBoxLayout()
        agent = ElidedLabel(f"{request.project.name} is waiting for approval", self)
        agent.setAccessibleDescription(request.project.label)
        agent.setToolTip(request.project.label)
        header.addWidget(agent, 1)
        if task := request.task:
            view = QPushButton("View task ›")
            view.setObjectName("viewTask")
            view.clicked.connect(lambda: self.task_requested.emit(task.id))
            header.addWidget(view)
        layout.addLayout(header)
        action = action_summary(request.tool, request.arguments)
        title = QLabel(f"{action[:1].upper()}{action[1:]}?")
        title.setObjectName("approvalTitle")
        title.setTextFormat(Qt.PlainText)
        title.setWordWrap(True)
        layout.addWidget(title)
        args = request.arguments
        command = args.get("command")
        command = command if isinstance(command, str) else ""
        has_command = bool(command)
        target = command if has_command else args.get("path") or args.get("file_path")
        if isinstance(target, str) and target:
            # Only the one-line preview is needed on the voice event loop.
            first = target[:160].splitlines()
            line = first[0] if first else ""
            preview = ElidedLabel(line + (" …" if len(line) < len(target) else ""), self)
            preview.setObjectName("actionPreview")
            preview.setToolTip("")
            layout.addWidget(preview)

        details = QPlainTextEdit()
        details.setAccessibleName("Exact action and working folder")
        details.setReadOnly(True)
        details.setMaximumHeight(108)
        layout.addWidget(details)
        details.hide()
        actions = QHBoxLayout()
        noun = "command" if has_command else "details"
        toggle = QPushButton(f"Show {noun}")
        toggle.setObjectName("approvalDetails")
        self.setFocusProxy(toggle)
        toggle.setCheckable(True)

        def show_details(open_: bool) -> None:
            if open_ and details.document().isEmpty():
                sections = [request.project.folder, request.tool]
                other = args
                if has_command:
                    sections.append(command)
                    other = {k: v for k, v in args.items() if k != "command"}
                if other:
                    sections.append(json.dumps(other, ensure_ascii=False, indent=2))
                if request.task:
                    sections.append(request.task.instruction)
                details.setPlainText("\n\n".join(sections))
            details.setVisible(open_)
            toggle.setText(f"Hide {noun}" if open_ else f"Show {noun}")

        toggle.toggled.connect(show_details)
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
                f"QLabel#actionPreview {{ color: {c['TEXT_SECONDARY']}; }}"
                f"QPushButton#viewTask {{ color: {c['ACCENT_BRAND']};"
                " background: transparent; padding: 2px 4px; }"
                "QPushButton#approvalDetails { background: transparent;"
                f" color: {c['ACCENT_BRAND']}; }}"
                f"QPushButton#allowOnce {{ background: {c['ACCENT_BRAND']};"
                f" color: {c['BG_PRIMARY']}; }}"
                f"QPushButton:focus {{ border: 1px solid {c['TEXT_PRIMARY']}; }}"
            ),
        )


class ACPPermissions(QStackedWidget):
    changed = Signal()
    task_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setStyleSheet("ACPPermissions { background: transparent; }")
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
        card.task_requested.connect(self.task_requested)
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
