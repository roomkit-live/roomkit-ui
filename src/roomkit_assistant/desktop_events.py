"""Desktop events handed to the live session's agent, through roomkit's
reported events (RFC §10.1.2, §6.5 A source that delivers).

While the user talks with the assistant, something happens on the desktop:
the agent hears of it, judges whether the user needs to know, tells them, and
acts only on their yes.

- :class:`FolderEventSource` is a roomkit ``BaseSourceProvider``. Each file
  that appears in a watched folder is an event, emitted as a report
  (``EventReport``: kind, priority): a small text file's text
  (``echo "…" > <folder>/x.txt`` stands in for any notification), or "a new
  file: <name>" for any other. A name starting ``urgent-`` reports at the
  ``high`` priority, ``fyi-`` at ``low``. A downloads folder reports each
  file once it has finished downloading (``files.download_finished``, with
  its absolute path, which the file tools take).
- :class:`DesktopEvents` attaches one to each Live session on the app's kit
  (``attach_source(..., delivery=...)`` through its ``SessionKit``); the
  session's end detaches it.
  :func:`decide` is the app's choice for each event: to the session's agent
  after the speech under way (``wait_for_idle``), a ``low`` one silent (shown
  in the room, read by no agent), none outside a Live session.
- Each report is a REPORT event stored in the session's room; an
  ``AFTER_BROADCAST`` hook shows it in the chat, as the room's members are
  shown what their agents are told.

roomkit marks the event as one nobody in the conversation said, its content
fenced, and submits it to the speak policy (a realtime session takes it with
the ``event`` intent): the app writes no prompt of its own.

Turned on in Settings → Integrations → Tools (Desktop events), read again at
each session: finished downloads (the desktop's Downloads folder, or another
the user picks) and an event folder whose files stand in for notifications.
Live sessions only (Voice Channel and realtime), not typed turns.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from roomkit.models import (
    EventReport,
    EventType,
    HookExecution,
    HookTrigger,
    InboundMessage,
    TextContent,
)

# TODO(roomkit): a source tells its status and reads its stop through the
# protected helpers of BaseSourceProvider (_set_status, _should_stop, …), the
# only way the kit announces its connections; a public subclass API would
# replace them.
from roomkit.sources import BaseSourceProvider, EmitCallback, SourceDelivery, SourceStatus

from roomkit_assistant.engine_state import EngineState

logger = logging.getLogger(__name__)

# Settings → Integrations → Tools: finished downloads on or off, and their
# folder (empty for the desktop's Downloads); the event folder (empty: none).
DOWNLOADS_SETTING = "desktop_events_downloads"
DOWNLOADS_FOLDER_SETTING = "desktop_events_downloads_folder"
FOLDER_SETTING = "desktop_events_folder"
SOURCE_ID = "desktop"
DOWNLOADS_CHANNEL = "desktop-downloads"
POLL_S = 1.0
# A text file up to this size is the event's text; past it, only its name.
MAX_TEXT_BYTES = 4096
_TEXT_SUFFIXES = frozenset({"", ".txt", ".md"})
# Files a browser or a copy is still writing: their final name follows.
_PARTIAL_SUFFIXES = (".crdownload", ".download", ".part", ".partial", ".tmp")
# A file name's prefix as the event's priority, so that a test can pick one.
_PRIORITIES = (("urgent-", "high"), ("fyi-", "low"))


class FolderEventSource(BaseSourceProvider):
    """Each file that appears in *folder*, or is written again, as an event.

    What the folder holds when the source starts is no event. Hidden files
    and files still being written are left out until they are complete.
    """

    def __init__(self, folder: Path, *, poll: float = POLL_S, downloads: bool = False) -> None:
        super().__init__()
        self._folder = folder
        self._poll = poll
        # A downloads folder: every file is a download that finished, its
        # text never read as a notification.
        self._downloads = downloads

    @property
    def name(self) -> str:
        # The report's source, which the agent reads: no path in it.
        return SOURCE_ID

    async def start(self, emit: EmitCallback) -> None:
        self._reset_stop()
        self._set_status(SourceStatus.CONNECTING)
        # Off the loop: a folder like Downloads may hold thousands of files.
        seen = await asyncio.to_thread(self._files)
        # A download is reported once it has stopped changing for a poll: a
        # file written under its final name is still growing until then.
        settling: dict[str, int] = {}
        self._set_status(SourceStatus.CONNECTED)
        while not self._should_stop():
            await asyncio.sleep(self._poll)
            files = await asyncio.to_thread(self._files)
            changed = {n for n, written in files.items() if seen.get(n) != written}
            if self._downloads:
                ready = {
                    n
                    for n, written in settling.items()
                    if n not in changed and files.get(n) == written
                }
                settling = {n: files[n] for n in changed} | {
                    n: w for n, w in settling.items() if n not in ready and n in files
                }
                due = sorted(n for n in ready if _finished(self._folder / n))
            else:
                due = sorted(changed)
            for name in due:
                message = await asyncio.to_thread(self._message, self._folder / name)
                self._record_message()
                result = await emit(message)
                outcome = result.delivery_outcome
                logger.info(
                    "Desktop event %s: %s %s",
                    name,
                    outcome.status if outcome else ("blocked" if result.blocked else "entered"),
                    (outcome.reason if outcome else result.reason) or "",
                )
            seen = files

    def _files(self) -> dict[str, int]:
        """Each complete file of the folder, with when it was last written."""
        self._folder.mkdir(parents=True, exist_ok=True)
        with os.scandir(self._folder) as entries:
            return {
                entry.name: entry.stat().st_mtime_ns
                for entry in entries
                if entry.is_file()
                and not entry.name.startswith(".")
                and not entry.name.lower().endswith(_PARTIAL_SUFFIXES)
            }

    def _message(self, path: Path) -> InboundMessage:
        if self._downloads:
            return _download(path)
        text = _text_of(path)
        return InboundMessage(
            channel_id=SOURCE_ID,
            sender_id=SOURCE_ID,
            content=TextContent(body=text or f"A new file appeared: {path.name}"),
            report=EventReport(
                source=SOURCE_ID,
                kind="notification" if text else "file_created",
                priority=_priority(path.name),
            ),
            metadata={"file": path.name},
        )


def _download(path: Path) -> InboundMessage:
    """A file that finished downloading, named by its absolute path: the file
    tools take one."""
    where = str(path.resolve())
    return InboundMessage(
        channel_id=DOWNLOADS_CHANNEL,
        sender_id=SOURCE_ID,
        content=TextContent(body=f"A download finished: {path.name}, at {where}."),
        report=EventReport(source=SOURCE_ID, kind="files.download_finished"),
        metadata={"file": path.name, "path": where},
    )


def _finished(path: Path) -> bool:
    """Whether *path* is a whole download: Firefox writes an empty file under
    the final name beside ``<name>.part`` until it is done."""
    try:
        if path.stat().st_size == 0:
            return False
    except OSError:
        return False
    return not path.with_name(path.name + ".part").exists()


def _priority(name: str) -> Any:
    lowered = name.lower()
    return next((p for prefix, p in _PRIORITIES if lowered.startswith(prefix)), "normal")


def _text_of(path: Path) -> str:
    """The text of a small text file, "" for any other."""
    if path.suffix.lower() not in _TEXT_SUFFIXES:
        return ""
    try:
        if path.stat().st_size > MAX_TEXT_BYTES:
            return ""
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _summary(text: str, limit: int = 120) -> str:
    line = " ".join(text.split())
    return line if len(line) <= limit else line[: limit - 1] + "…"


def default_downloads() -> Path | None:
    """The desktop's Downloads folder; None where it has none (Qt answers the
    home folder itself for a location the desktop lacks)."""
    from PySide6.QtCore import QStandardPaths

    found = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
    home = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.HomeLocation)
    if found in ("", ".", home) or Path(found) == Path.home():
        return None
    return Path(found)


def chosen_sources(read: Callable[[str], Any] | None = None) -> tuple[Path | None, Path | None]:
    """The event folder and the downloads folder the user turned on, None for
    each that is off; *read* gives one setting (``settings.load_setting``,
    which reads no secret)."""
    if read is None:
        from roomkit_assistant.settings import load_setting

        read = load_setting
    folder = str(read(FOLDER_SETTING) or "").strip()
    downloads = None
    if read(DOWNLOADS_SETTING):
        chosen = str(read(DOWNLOADS_FOLDER_SETTING) or "").strip()
        downloads = Path(chosen).expanduser() if chosen else default_downloads()
    return (Path(folder).expanduser() if folder else None), downloads


def decide(engine: Any, message: InboundMessage) -> SourceDelivery | None:
    """The integrator's decision for one desktop event (RFC §6.5): to the
    live session's agent after the speech under way, a ``low`` one silent;
    nothing outside a Live session."""
    text = getattr(message.content, "body", "") or ""
    if engine.state != EngineState.ACTIVE or engine.is_text or engine._session is None:
        logger.info("Desktop event with no live session, not delivered: %s", _summary(text))
        return None
    silent = message.report is not None and message.report.priority == "low"
    # The Voice Channel's agent is its AIChannel, which a report names; a
    # realtime session is the agent a delivery tells, with no address. A
    # silent report asks no agent at all.
    realtime = engine._ai_channel is None
    return SourceDelivery(
        room_id=engine._room_id,
        addressed_to=None if realtime or silent else ["ai"],
        strategy="wait_for_idle",
        silent=silent,
    )


def show_reports(engine: Any, kit: Any) -> None:
    """Show each report the session's room stores in the chat, once the room
    broadcast it (RFC §10.1.2 rule 1): what the user sees is the room's
    record, a hook's silence or block included. *kit* is the session's
    ``SessionKit``, which removes the hook at its end."""

    @kit.hook(HookTrigger.AFTER_BROADCAST, HookExecution.ASYNC)
    async def _shown(event: Any, context: Any) -> None:
        if event.type != EventType.REPORT:
            return
        silent = bool(event.metadata.get("silent"))
        label = "Desktop event (silent)" if silent else "Desktop event"
        text = getattr(event.content, "body", "") or ""
        engine._safe_emit(engine.session_notice, f"{label}: {_summary(text)}")


class DesktopEvents:
    """The app's desktop events: the folder sources the settings turn on,
    attached to each Live session (its ``SessionKit``), whose end detaches
    them. Folders given here stand for the settings (tests)."""

    def __init__(
        self, engine: Any, folder: Path | None = None, downloads: Path | None = None
    ) -> None:
        self._engine = engine
        self._folder = folder
        self._downloads = downloads
        self._given = folder is not None or downloads is not None
        self._attached_to: Any = None
        self._tasks: set[asyncio.Future[None]] = set()
        self._started = False

    def start(self) -> None:
        if not self._started:
            self._engine.state_changed.connect(self._on_state)
            self._started = True

    async def stop(self) -> None:
        if self._started:
            self._started = False
            with contextlib.suppress(Exception):
                self._engine.state_changed.disconnect(self._on_state)
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    def _on_state(self, state: str) -> None:
        session = self._engine._session_kit
        if state != EngineState.ACTIVE or self._engine.is_text or session is None:
            return
        if session is self._attached_to:
            return  # this session holds them already
        self._attached_to = session
        task = asyncio.ensure_future(self.attach(session))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def attach(self, session: Any) -> None:
        """Attach fresh folder sources to *session* (a ``SessionKit``), each
        event delivered as :func:`decide` says; its end detaches them. A
        session that ended meanwhile gets none."""
        if session.detached:
            return
        folder, downloads = (self._folder, self._downloads) if self._given else chosen_sources()
        if folder is None and downloads is None:
            return
        logger.info("Desktop events from %s, downloads from %s", folder, downloads)
        sources = []
        if folder is not None:
            sources.append((SOURCE_ID, FolderEventSource(folder)))
        if downloads is not None:
            sources.append((DOWNLOADS_CHANNEL, FolderEventSource(downloads, downloads=True)))
        try:
            show_reports(self._engine, session)
            for channel_id, source in sources:
                if session.detached:
                    return  # it ended while the source before attached
                await session.attach_source(
                    channel_id,
                    source,
                    delivery=lambda message: decide(self._engine, message),
                )
        except Exception:
            logger.exception("Desktop events not attached to the session")
