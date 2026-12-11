"""Desktop events handed to the live session's agent, through roomkit's
reported events (RFC §10.1.2, §6.5 A source that delivers).

While the user talks with the assistant, something happens on the desktop:
the agent hears of it, judges whether the user needs to know, tells them, and
acts only on their yes.

- The folders are watched by roomkit-tools' ``FolderEventSource``: the
  regular files created or written again directly in a folder, links and
  subfolders left out, what it holds at the start no event. roomkit-tools'
  ``reported_events`` makes it a roomkit source; :func:`folder_source` gives
  it the app's reports. A small text file's text is the event
  (``echo "…" > <folder>/x.txt`` stands in for any notification), any other
  file "a new file: <name>"; a name starting ``urgent-`` reports at the
  ``high`` priority, ``fyi-`` at ``low``. A downloads folder reports each file
  once it has stopped changing and is whole (``files.download_finished``, with
  its absolute path, which the file tools take). Hidden files and files a
  browser is still writing are no event.
- :class:`DesktopEvents` attaches them to each Live session on the app's kit
  (``attach_source(..., delivery=...)`` through its ``SessionKit``); the
  session's end detaches them.
  :func:`decide` is the app's choice for each event: to the session's agent
  after the speech under way (``wait_for_idle``), a ``low`` one silent (shown
  in the room, read by no agent), none outside a Live session.
- Each report is a REPORT event stored in the session's room; an
  ``AFTER_BROADCAST`` hook shows it in the chat, as the room's members are
  shown what their agents are told.

roomkit marks the event as one nobody in the conversation said, its content
fenced, and submits it to the speak policy (a realtime session takes it with
the ``event`` intent): the app writes no prompt of its own. Logs name no file
and quote no notification.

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
import stat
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
from roomkit.sources import SourceDelivery, SourceProvider
from roomkit_tools import FolderEventSource, reported_events

from roomkit_assistant.engine_state import EngineState

logger = logging.getLogger(__name__)

# Settings → Integrations → Tools: finished downloads on or off, and their
# folder (empty for the desktop's Downloads); the event folder (empty: none).
DOWNLOADS_SETTING = "desktop_events_downloads"
DOWNLOADS_FOLDER_SETTING = "desktop_events_downloads_folder"
FOLDER_SETTING = "desktop_events_folder"
SOURCE_ID = "desktop"
DOWNLOADS_CHANNEL = "desktop-downloads"
# How often a folder is read again (roomkit-tools takes 50 to 60,000 ms).
POLL_MS = 1000
# A text file up to this size is the event's text; past it, only its name.
MAX_TEXT_BYTES = 4096
_TEXT_SUFFIXES = frozenset({"", ".txt", ".md"})
# Files a browser or a copy is still writing: their final name follows.
_PARTIAL_SUFFIXES = (".crdownload", ".download", ".part", ".partial", ".tmp")
# A file name's prefix as the event's priority, so that a test can pick one.
_PRIORITIES = (("urgent-", "high"), ("fyi-", "low"))


def folder_source(
    folder: Path, *, downloads: bool = False, poll_ms: int = POLL_MS
) -> SourceProvider:
    """roomkit-tools' events of *folder*, reported as the app's desktop events.

    The folder is created when missing. Each session (each start of the
    source) opens a stream of its own, so what the folder holds then is no
    event. A downloads folder waits for a file to stop changing.
    """
    folder = folder.absolute()

    async def open_events() -> FolderEventSource:
        await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
        return await FolderEventSource.create(
            folder, wait_for_stable=downloads, poll_interval_ms=poll_ms
        )

    async def to_message(event: dict[str, Any]) -> InboundMessage | None:
        # Off the loop: a notification's text is read from the file.
        return await asyncio.to_thread(_message, folder, event, downloads)

    return reported_events(SOURCE_ID, open_events, to_message=to_message)


def _message(folder: Path, event: dict[str, Any], downloads: bool) -> InboundMessage | None:
    """The report of one observed file, None for no event: a hidden file, one
    still being written, or one that is no longer the file observed (its next
    event will tell, once it stops changing)."""
    name, size = event.get("name"), event.get("size_bytes")
    if not isinstance(name, str) or not isinstance(size, int) or not _reported_name(name):
        return None
    path = folder / name
    message: InboundMessage | None
    try:
        if downloads:
            # Firefox writes an empty file under the final name beside
            # <name>.part until it is done.
            if not size or os.path.lexists(folder / (name + ".part")):
                return None
            if not _still(path.lstat(), size):
                return None
            message = _download(path)
        else:
            message = _notification(path, size)
    except OSError:
        return None  # gone since it was observed
    if message is not None:
        logger.info("Desktop event reported")
    return message


def _reported_name(name: str) -> bool:
    """A plain file name directly in the folder: no hidden file, none a
    browser or a copy is still writing."""
    separators = [sep for sep in (os.sep, os.altsep) if sep]
    return (
        bool(name)
        and not any(sep in name for sep in separators)
        and not name.startswith(".")
        and not name.lower().endswith(_PARTIAL_SUFFIXES)
    )


def _still(info: os.stat_result, size: int) -> bool:
    """Whether *info* is still the regular file observed at *size* bytes."""
    return stat.S_ISREG(info.st_mode) and info.st_size == size


def _notification(path: Path, size: int) -> InboundMessage | None:
    try:
        text = _text_of(path, size)
    except PermissionError:
        text = ""
    if text is None:
        return None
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
    where = str(path.absolute())
    return InboundMessage(
        channel_id=DOWNLOADS_CHANNEL,
        sender_id=SOURCE_ID,
        content=TextContent(body=f"A download finished: {path.name}, at {where}."),
        report=EventReport(source=SOURCE_ID, kind="files.download_finished"),
        metadata={"file": path.name, "path": where},
    )


def _priority(name: str) -> Any:
    lowered = name.lower()
    return next((p for prefix, p in _PRIORITIES if lowered.startswith(prefix)), "normal")


def _text_of(path: Path, size: int) -> str | None:
    """The text of a small text file, "" for any other file, None when the
    file is no longer the one observed. Read from one regular file, never
    through a link, checked on its open descriptor and bounded."""
    if path.suffix.lower() not in _TEXT_SUFFIXES or size > MAX_TEXT_BYTES:
        return "" if _still(path.lstat(), size) else None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags | getattr(os, "O_BINARY", 0)), "rb") as stream:
        if not _still(os.fstat(stream.fileno()), size):
            return None
        data = stream.read(MAX_TEXT_BYTES + 1)
    return data.decode("utf-8", errors="replace").strip() if len(data) <= MAX_TEXT_BYTES else ""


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
    if engine.state != EngineState.ACTIVE or engine.is_text or engine._session is None:
        logger.info("Desktop event skipped because there is no active voice session")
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
        logger.info("Attaching desktop event sources to the live session")
        sources = []
        if folder is not None:
            sources.append((SOURCE_ID, folder_source(folder)))
        if downloads is not None:
            sources.append((DOWNLOADS_CHANNEL, folder_source(downloads, downloads=True)))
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
