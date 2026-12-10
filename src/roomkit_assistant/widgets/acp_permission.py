"""Pending coding agent permissions stay reachable across conversations."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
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

if TYPE_CHECKING:
    from roomkit_assistant.acp_agents import ACPPermission


class ACPPermissions(QStackedWidget):
    def __init__(self) -> None:
        super().__init__()
        self.hide()

    def ask(self, request: ACPPermission) -> None:
        card = QFrame()
        card.setObjectName("settingsCard")
        layout = QVBoxLayout(card)
        question = QLabel(request.question)
        question.setTextFormat(Qt.PlainText)
        question.setWordWrap(True)
        layout.addWidget(question)
        if request.arguments:
            arguments = QPlainTextEdit()
            arguments.setReadOnly(True)
            arguments.setAccessibleName("Requested tool arguments")
            arguments.setPlainText(json.dumps(request.arguments, ensure_ascii=False, indent=2))
            arguments.setMaximumHeight(80)
            layout.addWidget(arguments)
        actions = QHBoxLayout()
        actions.addStretch()
        for title, answer in (("Deny", False), ("Allow", True)):
            button = QPushButton(title)
            button.clicked.connect(lambda _checked=False, value=answer: request.answer(value))
            actions.addWidget(button)
        layout.addLayout(actions)
        self.addWidget(card)
        self.show()

        def remove(_future: object) -> None:
            if isValid(card):
                self.removeWidget(card)
                card.deleteLater()
                self.setVisible(bool(self.count()))

        request.future.add_done_callback(remove)
