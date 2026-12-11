"""Desktop events: the folder source, the app's decision, and the reported
event reaching a real kit's agent."""

from __future__ import annotations

import asyncio
import os
from types import SimpleNamespace
from typing import Any

import pytest
from roomkit import RoomKit
from roomkit.channels import AIChannel, WebSocketChannel
from roomkit.models import EventReport, EventType, InboundMessage, InboundResult, TextContent
from roomkit.models.enums import ChannelCategory
from roomkit.providers.ai.mock import MockAIProvider
from roomkit.sources import SourceDelivery, SourceStatus

from roomkit_assistant import desktop_events
from roomkit_assistant.desktop_events import DesktopEvents, FolderEventSource, decide, show_reports
from roomkit_assistant.engine_state import EngineState
from roomkit_assistant.session_kit import SessionKit


async def _collect(source: FolderEventSource, act: Any, count: int) -> list[InboundMessage]:
    received: list[InboundMessage] = []
    done = asyncio.Event()

    async def emit(message: InboundMessage) -> InboundResult:
        received.append(message)
        if len(received) >= count:
            done.set()
        return InboundResult()

    task = asyncio.create_task(source.start(emit))
    while source.status != SourceStatus.CONNECTED:
        await asyncio.sleep(0.005)
    act()
    await asyncio.wait_for(done.wait(), 2)
    await source.stop()
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    return received


async def test_new_files_are_reported_events_and_what_was_there_is_not(tmp_path) -> None:
    (tmp_path / "old.txt").write_text("already there")
    source = FolderEventSource(tmp_path, poll=0.01)

    def act() -> None:
        (tmp_path / ".hidden").write_text("x")
        (tmp_path / "movie.mp4.part").write_bytes(b"x")
        (tmp_path / "note.txt").write_text("  Slack — Marc: are you joining?\n")
        (tmp_path / "report.pdf").write_bytes(b"%PDF")

    received = await _collect(source, act, 2)

    by_file = {m.metadata["file"]: m for m in received}
    assert set(by_file) == {"note.txt", "report.pdf"}
    note, pdf = by_file["note.txt"], by_file["report.pdf"]
    assert note.event_type == EventType.MESSAGE
    assert note.content.body == "Slack — Marc: are you joining?"
    assert note.report == EventReport(source="desktop", kind="notification")
    assert pdf.content.body == "A new file appeared: report.pdf"
    assert pdf.report == EventReport(source="desktop", kind="file_created")


async def test_a_file_name_prefix_is_the_event_s_priority(tmp_path) -> None:
    source = FolderEventSource(tmp_path, poll=0.01)

    def act() -> None:
        (tmp_path / "urgent-1.txt").write_text("Build failed")
        (tmp_path / "fyi-2.txt").write_text("Spotify updated")

    received = await _collect(source, act, 2)
    priorities = {m.metadata["file"]: m.report.priority for m in received}
    assert priorities == {"urgent-1.txt": "high", "fyi-2.txt": "low"}


async def test_a_large_text_file_gives_its_name_only(tmp_path) -> None:
    source = FolderEventSource(tmp_path, poll=0.01)
    received = await _collect(source, lambda: (tmp_path / "big.txt").write_text("x" * 5000), 1)
    assert received[0].content.body == "A new file appeared: big.txt"
    assert received[0].report.kind == "file_created"


async def test_a_file_written_again_is_another_event(tmp_path) -> None:
    note = tmp_path / "1.txt"
    note.write_text("first")
    source = FolderEventSource(tmp_path, poll=0.01)

    def act() -> None:
        note.write_text("second")
        stat = note.stat()  # a later write time, whatever the clock's resolution
        os.utime(note, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))

    received = await _collect(source, act, 1)
    assert received[0].content.body == "second"


def _engine(*, realtime: bool = False, state: EngineState = EngineState.ACTIVE) -> Any:
    notices: list[str] = []
    return SimpleNamespace(
        state=state,
        is_text=False,
        _session_kit=None,
        _session=object(),
        _ai_channel=None if realtime else object(),
        _room_id="conversation-1",
        session_notice=SimpleNamespace(emit=notices.append),
        _safe_emit=lambda signal, *args: signal.emit(*args),
        notices=notices,
    )


def _event(text: str, priority: Any = "normal") -> InboundMessage:
    return InboundMessage(
        channel_id="desktop",
        sender_id="desktop",
        content=TextContent(body=text),
        report=EventReport(source="desktop", kind="notification", priority=priority),
    )


def test_the_voice_channel_agent_is_told_after_the_speech_under_way() -> None:
    engine = _engine()
    assert decide(engine, _event("Build failed")) == SourceDelivery(
        room_id="conversation-1", addressed_to=["ai"], strategy="wait_for_idle"
    )


def test_a_realtime_session_is_addressed_as_itself() -> None:
    delivery = decide(_engine(realtime=True), _event("Build failed"))
    assert delivery is not None and delivery.addressed_to is None


def test_a_low_priority_event_is_shown_and_read_by_no_agent() -> None:
    engine = _engine()
    delivery = decide(engine, _event("Spotify updated", "low"))
    assert delivery is not None and delivery.silent and delivery.addressed_to is None


def test_no_live_session_delivers_nothing(caplog) -> None:
    engine = _engine(state=EngineState.IDLE)
    with caplog.at_level("INFO", logger=desktop_events.__name__):
        assert decide(engine, _event("Build failed")) is None
    assert "Desktop event skipped" in caplog.text
    assert "Build failed" not in caplog.text
    assert engine.notices == []


def test_event_file_must_still_be_the_scanned_file(tmp_path) -> None:
    source = FolderEventSource(tmp_path)
    path = tmp_path / "note.txt"
    path.write_text("ready")
    original = source._files(tmp_path.stat())[path.name]
    replacement = tmp_path / "new.txt"
    replacement.write_text("updated")
    replacement.replace(path)
    assert source._message(path, original) is None
    path.unlink()
    assert source._message(path, original) is None


def test_folder_scan_reports_original_files_once(tmp_path) -> None:
    source = FolderEventSource(tmp_path)
    note = tmp_path / "note.md"
    note.write_text("ready")
    try:
        (tmp_path / "alias.md").symlink_to(note)
    except OSError:
        pytest.skip("Creating symbolic links requires permission on this filesystem")
    assert set(source._files(tmp_path.stat())) == {note.name}


def test_notification_size_is_bounded_even_if_a_file_grows(tmp_path) -> None:
    source = FolderEventSource(tmp_path)
    path = tmp_path / "notice.txt"
    path.write_text("draft")
    original = path.stat()
    with path.open("ab") as stream:
        stream.write(b"x" * desktop_events.MAX_TEXT_BYTES)
    message = source._message(path, original)
    assert message is not None and message.report.kind == "file_created"


class _Kit:
    def __init__(self) -> None:
        self.attached: list[tuple[str, Any]] = []

    async def attach_source(self, channel_id: str, source: Any, **options: Any) -> None:
        self.attached.append((channel_id, source))
        assert callable(options["delivery"])

    def hook(self, *args: Any, **kwargs: Any) -> Any:
        return lambda fn: fn


async def test_each_live_session_gets_one_source(tmp_path) -> None:
    """One kit for the app: what a source is attached to is each session."""
    engine = _engine()
    engine.state_changed = SimpleNamespace(connect=lambda slot: None, disconnect=lambda s: None)
    events = DesktopEvents(engine, tmp_path)
    events.start()
    kit = _Kit()
    first, second = SessionKit(kit), SessionKit(kit)
    for session in (first, first, second):
        engine._session_kit = session
        events._on_state(EngineState.ACTIVE)
        await asyncio.sleep(0)
    await events.stop()
    assert [channel for channel, _source in kit.attached] == ["desktop", "desktop"]


async def test_a_session_that_ended_before_its_turn_gets_no_source(tmp_path) -> None:
    session = SessionKit(_Kit())
    await session.detach()

    await DesktopEvents(_engine(), tmp_path).attach(session)

    assert session.kit.attached == []


async def test_the_sessions_end_takes_its_source_and_hook_off_the_kit(tmp_path) -> None:
    """The next session attaches its own: nothing of this one stays on the kit."""
    kit = RoomKit()
    try:
        session = SessionKit(kit)
        await DesktopEvents(_engine(), tmp_path).attach(session)
        assert set(kit.list_sources()) == {"desktop"}

        await session.detach()

        assert kit.list_sources() == {}
        assert not kit.hook_engine.remove_global_hook("session:shown")
    finally:
        await kit.close()


async def test_a_desktop_event_reaches_the_kit_s_agent_as_a_reported_event(tmp_path) -> None:
    """End to end on roomkit's branch: the source attached with the app's
    decision, its event stored in the room as a report, shown in the chat,
    and read by the room's agent marked as one; a low one is shown and read
    by no agent."""
    provider = MockAIProvider(responses=["Marc asks whether you are joining."])
    kit = RoomKit()
    kit.register_channel(AIChannel("ai", provider=provider))
    # The transport that carries it: the app's is its voice channel.
    kit.register_channel(WebSocketChannel("ws"))
    await kit.create_room(room_id="conversation-1")
    await kit.attach_channel("conversation-1", "ws")
    await kit.attach_channel("conversation-1", "ai", category=ChannelCategory.INTELLIGENCE)
    engine = _engine()
    show_reports(engine, kit)
    await kit.attach_source(
        "desktop",
        FolderEventSource(tmp_path, poll=0.01),
        delivery=lambda message: decide(engine, message),
    )
    try:
        await asyncio.sleep(0.05)
        (tmp_path / "fyi-0.txt").write_text("Spotify 1.2.48 installed")
        (tmp_path / "urgent-1.txt").write_text("Slack — Marc: are you joining?")
        for _ in range(200):
            if provider.calls and len(engine.notices) == 2:
                break
            await asyncio.sleep(0.01)
    finally:
        await kit.close()

    (call,) = provider.calls
    text = str(call.messages[-1].content)
    assert "Source: desktop." in text and "Priority: high." in text
    assert "<reported_event>\nSlack — Marc: are you joining?\n</reported_event>" in text
    assert "Spotify" not in str([m.content for m in call.messages])
    assert engine.notices == [
        "Desktop event (silent): Spotify 1.2.48 installed",
        "Desktop event: Slack — Marc: are you joining?",
    ]
    timeline = await kit.store.list_events("conversation-1")
    reports = [e for e in timeline if e.type == EventType.REPORT]
    assert [e.metadata["report"]["priority"] for e in reports] == ["low", "high"]
    assert reports[0].metadata.get("silent") is True


async def test_a_download_is_reported_once_whole_and_settled(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    source = FolderEventSource(downloads, poll=0.01, downloads=True)

    def act() -> None:
        (downloads / "movie.mp4.crdownload").write_bytes(b"x")  # still downloading
        (downloads / "notes.txt").write_text("a text file is a download too")
        (downloads / "firefox.pdf").write_bytes(b"")  # Firefox's placeholder
        (downloads / "firefox.pdf.part").write_bytes(b"%PDF")

    received = await _collect(source, act, 1)

    (message,) = received
    where = str((downloads / "notes.txt").resolve())
    assert message.content.body == f"A download finished: notes.txt, at {where}."
    assert message.report == EventReport(source="desktop", kind="files.download_finished")
    assert message.metadata == {"file": "notes.txt", "path": where}


def _settings(**values: Any) -> Any:
    stored = {
        desktop_events.DOWNLOADS_SETTING: False,
        desktop_events.DOWNLOADS_FOLDER_SETTING: "",
        desktop_events.FOLDER_SETTING: "",
        **values,
    }
    return stored.__getitem__


def test_no_desktop_event_is_on_by_default() -> None:
    assert desktop_events.chosen_sources(_settings()) == (None, None)


def test_finished_downloads_watch_the_desktops_downloads_unless_another_is_chosen(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setattr(desktop_events, "default_downloads", lambda: tmp_path / "Downloads")
    on = {desktop_events.DOWNLOADS_SETTING: True}

    assert desktop_events.chosen_sources(_settings(**on)) == (None, tmp_path / "Downloads")
    chosen = {**on, desktop_events.DOWNLOADS_FOLDER_SETTING: str(tmp_path / "Inbox")}
    assert desktop_events.chosen_sources(_settings(**chosen)) == (None, tmp_path / "Inbox")


def test_a_downloads_folder_chosen_while_downloads_are_off_watches_nothing(tmp_path) -> None:
    off = {desktop_events.DOWNLOADS_FOLDER_SETTING: str(tmp_path)}
    assert desktop_events.chosen_sources(_settings(**off)) == (None, None)


def test_an_event_folder_is_on_once_chosen(tmp_path) -> None:
    chosen = {desktop_events.FOLDER_SETTING: str(tmp_path)}
    assert desktop_events.chosen_sources(_settings(**chosen)) == (tmp_path, None)


async def test_each_session_reads_the_settings_again(monkeypatch, tmp_path) -> None:
    """A folder turned on in Settings reaches the next session, no restart."""
    chosen: list[tuple[Any, Any]] = [(None, None), (None, tmp_path)]
    monkeypatch.setattr(desktop_events, "chosen_sources", lambda: chosen.pop(0))
    events = DesktopEvents(_engine())
    first, second = SessionKit(_Kit()), SessionKit(_Kit())

    await events.attach(first)
    await events.attach(second)

    assert first.kit.attached == []
    assert [channel for channel, _source in second.kit.attached] == [
        desktop_events.DOWNLOADS_CHANNEL
    ]
