"""Providers & keys → ChatGPT: sign in with the user's ChatGPT plan, or out.

The sign-in runs in the user's browser and belongs to the app
(``chatgpt_account.flow``): Settings may close while the browser is open, and
a reopened page shows it still waiting.  No key is typed here.
"""

from __future__ import annotations

import asyncio
from typing import Any

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget
from shiboken6 import isValid

from roomkit_assistant import chatgpt_account
from roomkit_assistant.features import unavailable_reason
from roomkit_assistant.widgets.settings.catalog_controls import CatalogRow
from roomkit_assistant.widgets.settings.controls import FeedbackLabel, label

_SUMMARY = "Conversation, text chat and tasks on your ChatGPT plan. No API key."
SEARCH_WORDS = "chatgpt openai sign in plan subscription account continue"


class ChatGptCard(CatalogRow):
    def __init__(self, settings: dict[str, Any]) -> None:
        super().__init__(symbol="◍")
        self._settings = settings
        self._account_id = str(settings.get(chatgpt_account.ACCOUNT_SETTING) or "")
        self._signed_in = False
        self.manage.clicked.connect(self._on_action)
        self.cancel = QPushButton("Cancel")
        self.cancel.setAutoDefault(False)
        self.cancel.setAccessibleName("Cancel the ChatGPT sign-in")
        self.cancel.clicked.connect(chatgpt_account.flow.cancel)
        actions = self.action_area.layout()
        assert actions is not None
        actions.addWidget(self.cancel)
        details = QWidget()
        details.setObjectName("settingsRow")
        rows = QVBoxLayout(details)
        rows.setContentsMargins(0, 0, 0, 0)
        self.link = QLabel()
        self.link.setObjectName("settingsHint")
        self.link.setWordWrap(True)
        self.link.setOpenExternalLinks(True)
        self.feedback = FeedbackLabel()
        rows.addWidget(self.link)
        rows.addWidget(self.feedback)
        rows.addWidget(
            label(
                "Your browser opens at OpenAI, then comes back here. The account's "
                "tokens stay on this computer, in the system keychain.",
                "settingsHint",
            )
        )
        self.grid.addWidget(details, 2, 0, 1, 3)
        self.refresh()

    def refresh(self) -> None:
        missing = unavailable_reason("chatgpt")
        pending = chatgpt_account.flow.pending is not None
        account = None
        error = ""
        if not missing:
            try:
                account = chatgpt_account.chosen_account(
                    {chatgpt_account.ACCOUNT_SETTING: self._account_id}
                )
            except Exception as exc:  # the account store: shown, never raised
                error = f"Accounts unreadable: {exc}"
        self._signed_in = account is not None
        if account is not None:
            self._account_id = account.id
        if missing:
            status, tone = "Component needed", "warning"
        elif pending:
            status, tone = "Waiting for your browser…", "neutral"
        elif account is not None:
            status, tone = f"Signed in · {account.email or 'ChatGPT account'}", "success"
        else:
            status, tone = "Not signed in", "neutral"
        self.set_summary("ChatGPT", _SUMMARY, status, tone)
        self.manage.setText("Sign out" if account is not None else chatgpt_account.SIGN_IN_LABEL)
        self.manage.setObjectName("" if account is not None else "settingsPrimary")
        self.manage.style().unpolish(self.manage)
        self.manage.style().polish(self.manage)
        self.manage.setVisible(not pending)
        self.manage.setEnabled(not missing)
        self.cancel.setVisible(pending)
        url = chatgpt_account.flow.url
        self.link.setText(
            f'If your browser did not open, <a href="{url}">open the sign-in page</a>.'
            if pending and url
            else ""
        )
        self.link.setVisible(pending and bool(url))
        text, outcome_tone = chatgpt_account.flow.outcome
        message = error or missing or (text if not pending else "")
        if not message and account is not None and chatgpt_account.tokens_in_file():
            message, outcome_tone = (
                "No system keychain here: the account's tokens are kept in a private file.",
                "warning",
            )
        self.feedback.set_status(message, "error" if error else outcome_tone)

    def _on_action(self) -> None:
        if self._signed_in:
            asyncio.ensure_future(self._sign_out(self._account_id))
        else:
            asyncio.ensure_future(self._sign_in())

    async def _sign_in(self) -> None:
        def open_url(url: str) -> None:
            QDesktopServices.openUrl(QUrl(url))
            if isValid(self):
                self.refresh()

        account = await chatgpt_account.flow.run(open_url)
        if not isValid(self):
            return
        if account is not None:
            self._account_id = account.id
        self.refresh()

    async def _sign_out(self, account_id: str) -> None:
        self.manage.setEnabled(False)
        message = await chatgpt_account.sign_out(account_id)
        outcome = (message, "warning") if message else ("Signed out", "neutral")
        chatgpt_account.flow.outcome = outcome
        if isValid(self):
            self.refresh()

    def get_settings(self) -> dict[str, Any]:
        return {chatgpt_account.ACCOUNT_SETTING: self._account_id if self._signed_in else ""}
