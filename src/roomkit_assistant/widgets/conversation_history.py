"""Conversation selection, autosave and history navigation for MainWindow."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QSettings, Qt, QTimer
from PySide6.QtWidgets import QDialog, QInputDialog, QLineEdit, QMessageBox
from shiboken6 import isValid

from roomkit_assistant.acp_result import AgentResult
from roomkit_assistant.conversation_titles import generate_title, title_transcript
from roomkit_assistant.conversations import Conversation, ConversationStore, conversation_context
from roomkit_assistant.engine_state import EngineState
from roomkit_assistant.widgets.conversation_drawer import ConversationDrawer

if TYPE_CHECKING:
    from roomkit_assistant.widgets.main_window import MainWindow

logger = logging.getLogger(__name__)


class ConversationHistory(QObject):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.window = window
        self.store = ConversationStore()
        self.current: Conversation | None = None
        self.drawer = ConversationDrawer(window._surface)
        self.drawer.new_requested.connect(self.new)
        self.drawer.selected.connect(self.select)
        self.drawer.rename_requested.connect(self.rename)
        self.drawer.delete_requested.connect(self.delete)
        self.drawer.closed.connect(self._closed)
        self._import_task: asyncio.Task | None = None
        self._delete_task: asyncio.Task | None = None
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(400)
        self._save_timer.timeout.connect(self.save)
        self._title_settings: dict = {}
        self._title_role = "conversation"
        self._title_tasks: dict[str, asyncio.Task] = {}
        self._title_attempted: set[str] = set()
        self._title_pending: tuple[str, dict, str] | None = None
        self._title_timer = QTimer(self)
        self._title_timer.setSingleShot(True)
        self._title_timer.timeout.connect(self._start_title)
        # What the running session runs, kept with its conversation once its
        # info arrives (usage and personality may come before it).
        self._session: dict = {}
        self._details_changed = False

    def agent_result(self, room: str, project: str, status: str, output: str) -> None:
        result = AgentResult(project, status, output)
        if self.current is not None and self.current.id == room:
            self.window._chat.add_agent_result(result)
            self.save()
            return
        self._append_to_room(room, result.message())

    def assistant_followup(self, room: str, text: str) -> None:
        if self.current is not None and self.current.id == room:
            self.window._chat.add_assistant_followup(text)
            self.save()
            return
        self._append_to_room(room, {"kind": "message", "role": "assistant", "text": text})

    def _append_to_room(self, room: str, entry: dict) -> None:
        conversation = self.store.get(room)
        if conversation is None:
            return  # The user deleted the originating conversation.
        conversation.update([*conversation.entries, entry])
        try:
            self.store.save(conversation)
        except Exception:
            self.store.keep_unsaved(conversation)
            logger.exception("Could not save the coding agent's result yet")
        if not self.drawer.isHidden():
            self._refresh()

    def session_started(self) -> None:
        """A new session: the last one's details stay until it says what it runs."""
        self._session = {}

    def note_session(self, **parts: object) -> None:
        """Keep what the running session runs (``info``, ``cost``,
        ``attitude``) with its conversation: saved with it, the session panel
        shows them once the session is over."""
        self._session.update(parts)
        if self.current is not None and "info" in self._session:
            self.current.details = dict(self._session)
            self._details_changed = True

    def saved_details(self) -> dict:
        """The open conversation's last session, while none runs: {} otherwise."""
        if self.current is None or self.window._engine.state not in (
            EngineState.IDLE,
            EngineState.ERROR,
        ):
            return {}
        return self.current.details

    def _show_title(self, title: str) -> None:
        self.window._header.set_conversation(title)
        self.window._header.set_details_available(bool(self.saved_details()))

    @property
    def busy(self) -> bool:
        return (
            self.window._stt.busy
            or self.window._start_pending
            or self.window._engine.state
            not in (
                EngineState.IDLE,
                EngineState.READY,
                EngineState.ERROR,
            )
        )

    def prepare(self, settings: dict, *, typed: bool = False) -> tuple[str, str]:
        if self.current is None:
            self.current = Conversation(persistent=bool(settings.get("conversation_memory", True)))
            self.window._chat.clear()
        else:
            self.current.persistent &= bool(settings.get("conversation_memory", True))
        # A private continuation stays private, including roomkit's own events.
        settings["conversation_memory"] = self.current.persistent
        self._title_settings = dict(settings)
        self._title_role = "text" if typed else "conversation"
        self._title_attempted.discard(self.current.id)
        self._show_title(self.current.title)
        return self.current.id, conversation_context(self.current.entries)

    def suggest_title(self, *, ended: bool = False) -> None:
        if self.current is None or self.current.title_source != "fallback":
            return
        self._title_pending = (self.current.id, dict(self._title_settings), self._title_role)
        # The engine does a final FD cleanup 100 ms after hangup. Requests
        # started afterwards keep their sockets until the next owned teardown.
        self._title_timer.start(250 if ended else 1000)

    def _start_title(self) -> None:
        pending, self._title_pending = self._title_pending, None
        if pending is None or self.window._engine.state not in (
            EngineState.ACTIVE,
            EngineState.IDLE,
            EngineState.READY,
        ):
            return
        conversation_id, settings, role = pending
        if conversation_id in self._title_tasks or conversation_id in self._title_attempted:
            return
        try:
            asyncio.get_running_loop()
            self.save()
            conversation = (
                self.current
                if self.current and self.current.id == conversation_id
                else self.store.get(conversation_id)
            )
            if conversation is None or conversation.title_source != "fallback":
                return
            transcript = title_transcript(conversation.entries)
            if not transcript:
                return
            self._title_attempted.add(conversation_id)
            self._title_tasks[conversation_id] = self.window._engine._create_owned_task(
                self._generate_title(conversation_id, transcript, settings, role),
                name="conversation_title",
            )
        except RuntimeError:
            return  # Synchronous previews have no async loop.
        except Exception:
            logger.exception("Could not prepare a conversation title")

    async def _generate_title(
        self, conversation_id: str, transcript: str, settings: dict, role: str
    ) -> None:
        try:
            title = await generate_title(transcript, settings, role=role)
            if title and isValid(self.window):
                self._apply_title(conversation_id, title, source="generated")
        except asyncio.CancelledError:
            self._title_attempted.discard(conversation_id)
            raise
        except Exception:
            logger.exception("Could not save a conversation title")
        finally:
            self._title_tasks.pop(conversation_id, None)

    def _apply_title(self, conversation_id: str, title: str, *, source: str) -> None:
        self.save()
        conversation = (
            self.current
            if self.current and self.current.id == conversation_id
            else self.store.get(conversation_id)
        )
        if conversation is None or (
            source == "generated" and conversation.title_source != "fallback"
        ):
            return
        previous = conversation.title, conversation.title_source
        conversation.rename(title, source=source)
        try:
            self.store.save(conversation)
        except Exception:
            conversation.title, conversation.title_source = previous
            raise
        if self.current and self.current.id == conversation_id:
            self._show_title(conversation.title)
        if not self.drawer.isHidden():
            self._refresh()

    def rename(self, conversation_id: str) -> None:
        if self.busy:
            return
        self.save()
        try:
            conversation = self.store.get(conversation_id)
            if conversation is None:
                return
            dialog = QInputDialog(self.drawer)
            dialog.setWindowTitle("Rename conversation")
            dialog.setLabelText("Conversation title")
            dialog.setTextValue(conversation.title)
            dialog.setOkButtonText("Save")
            field = dialog.findChild(QLineEdit)
            if field is not None:
                field.setMaxLength(80)
                field.selectAll()
            try:
                if dialog.exec() == QDialog.Accepted and dialog.textValue().strip():
                    self._apply_title(conversation_id, dialog.textValue(), source="manual")
            finally:
                dialog.deleteLater()
        except Exception:
            logger.exception("Could not rename the conversation")
            self.drawer.set_notice("The conversation could not be renamed. Please try again.")

    def delete(self, conversation_id: str) -> None:
        """Ask, then remove a conversation and everything kept of it."""
        if self.busy or (self._delete_task is not None and not self._delete_task.done()):
            return
        self.save()
        try:
            conversation = self.store.get(conversation_id)
        except Exception:
            logger.exception("Could not read the conversation to delete")
            conversation = None
        title = conversation.title if conversation is not None else "This conversation"
        if self._confirm_delete(title):
            self._delete_confirmed(conversation_id)

    def _confirm_delete(self, title: str) -> bool:
        box = QMessageBox(self.drawer)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Delete conversation?")
        box.setTextFormat(Qt.PlainText)
        box.setText(f"Delete “{title}”?")
        box.setInformativeText(
            "Its messages, what the assistant can recall of it and its background tasks "
            "are removed from this computer. This cannot be undone."
        )
        delete = box.addButton("Delete", QMessageBox.DestructiveRole)
        cancel = box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        try:
            box.exec()
            return box.clickedButton() is delete
        finally:
            box.deleteLater()

    def _delete_confirmed(self, conversation_id: str) -> None:
        # A text session waiting for the next message holds this history open.
        if self.window._finish_text_session(lambda: self._delete_confirmed(conversation_id)):
            return
        if self.current is not None and self.current.id == conversation_id:
            # Nothing of it may be saved again: the chat starts empty.
            self._save_timer.stop()
            self.current = None
            self.window._controls.clear_draft()
            self.window._chat.reset()
            self.window._active_app_widgets.clear()
            self._show_title("")
        if (task := self._title_tasks.pop(conversation_id, None)) is not None:
            task.cancel()
        if self._title_pending is not None and self._title_pending[0] == conversation_id:
            self._title_pending = None
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # A synchronous widget preview has no qasync loop.
        self._delete_task = loop.create_task(self._delete(conversation_id))

    async def _delete(self, conversation_id: str) -> None:
        try:
            await self.window._engine.cancel_project_tasks(conversation_id)
            await self.store.delete(conversation_id)
            self.window._agent_activity.forget(conversation_id)
        except Exception:
            logger.exception("Could not delete conversation %s", conversation_id)
            if isValid(self.drawer):
                self.drawer.set_notice("The conversation could not be deleted. Please try again.")
            return
        if isValid(self.drawer):
            self._refresh()

    def close(self) -> None:
        self._title_timer.stop()
        self._title_pending = None
        if self.window._engine.state in (EngineState.IDLE, EngineState.READY):
            for task in self._title_tasks.values():
                task.cancel()

    def changed(self) -> None:
        if self.current is not None:
            self._save_timer.start()

    def save(self) -> None:
        self._save_timer.stop()
        if self.current is None:
            return
        entries = self.window._chat.snapshot()
        if entries == self.current.entries and not self._details_changed:
            self.store.retry_unsaved()
            return
        self.current.update(entries)
        self._details_changed = False
        try:
            self.store.save(self.current)
        except Exception:
            # A database another write holds, a full disk: kept, and written
            # with the next message or when the app quits.
            if self.store.keep_unsaved(self.current):
                logger.exception("Could not save the conversation")
                self.window._chat.add_error(
                    "Could not save this conversation yet. It is tried again as you go on."
                )
        else:
            self.store.retry_unsaved()
        self._show_title(self.current.title)

        if not self.drawer.isHidden():
            self._refresh()

    def show(self) -> None:
        if not self.drawer.isHidden():
            return
        self.save()
        self.drawer.set_busy(self.busy)
        self._refresh()
        self.drawer.present()
        if not QSettings().value("room/conversation_memory", True, type=bool) and not self.busy:
            self.drawer.set_notice("History saving is off. New messages stay in this app session.")
        # Existing saved history can be read/repaired even when new saves are off.
        if self.store.path.exists():
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return  # A synchronous widget preview has no qasync loop.
            if self._import_task is None or self._import_task.done():
                self._import_task = loop.create_task(self._import_legacy())

    async def _import_legacy(self) -> None:
        try:
            await self.store.import_legacy()
            if isValid(self.drawer):
                self._refresh()
        except Exception:
            logger.exception("Could not read earlier conversation history")
            if isValid(self.drawer):
                self.drawer.set_notice("Earlier history could not be loaded. Please try again.")

    def _refresh(self) -> None:
        try:
            items = self.store.list()
        except Exception:
            logger.exception("Could not list conversations")
            self.drawer.set_notice(
                "History could not be loaded. Your current conversation is still open."
            )
            return
        self.drawer.set_conversations(items, self.current.id if self.current else "")

    def _closed(self) -> None:
        header = self.window._header if self.window._header.isVisible() else self.window._info_bar
        header._history.setFocus()

    def new(self) -> None:
        if self.busy:
            return
        if self.window._finish_text_session(self.new):
            return
        self.save()
        self.current = None
        self.window._controls.clear_draft()
        self.window._chat.reset()
        self.window._active_app_widgets.clear()
        self._show_title("")
        self.drawer.dismiss()

    def select(self, conversation_id: str) -> None:
        if self.busy:
            return
        if self.current is not None and conversation_id == self.current.id:
            self.drawer.dismiss()
            return
        if self.window._finish_text_session(lambda: self.select(conversation_id)):
            return
        self.save()
        try:
            conversation = self.store.get(conversation_id)
            if conversation is None:
                self.drawer.set_notice("This conversation is no longer available.")
                return
            self.window._chat.restore(conversation.entries)
        except Exception:
            logger.exception("Could not restore conversation %s", conversation_id)
            self.drawer.set_notice("This conversation could not be opened.")
            return
        self.current = conversation
        self.window._controls.clear_draft()
        self.window._active_app_widgets.clear()
        self._show_title(conversation.title)
        self.drawer.dismiss()
