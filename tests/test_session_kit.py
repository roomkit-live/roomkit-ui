"""One roomkit kit for the app's lifetime: each session attaches its channels,
hooks and sources through a ``SessionKit`` and takes them off at its end.

A second session in the same process (stop then start, text and voice in
turn, another conversation, the watchdog's reconnect) must find the kit
holding nothing of the first: no channel id taken, no hook firing twice.
These run real roomkit kits.
"""

from __future__ import annotations

import asyncio

import pytest
from roomkit import ChannelCategory, RoomKit, SMSChannel, WebSocketChannel
from roomkit.channels import AIChannel
from roomkit.core.hooks import HookResult
from roomkit.models import HookExecution, HookTrigger, TaskStatus
from roomkit.providers.ai import AIProvider, AIResponse, MockAIProvider
from roomkit.providers.sms import MockSMSProvider
from roomkit.voice.tts import MockTTSProvider
from vc_harness import FakeEngine, open_session, until

from roomkit_assistant.hooks import register_tool_intents
from roomkit_assistant.session_kit import SessionKit


def _text_session(kit: RoomKit) -> SessionKit:
    session = SessionKit(kit)
    session.register_channel(WebSocketChannel("text"))
    session.register_channel(AIChannel("ai", provider=MockAIProvider(responses=["Hi."])))
    return session


async def test_the_next_session_takes_the_same_channel_ids_and_hook_names() -> None:
    kit = RoomKit()
    try:
        first = _text_session(kit)
        register_tool_intents(first, {})

        await first.detach()

        assert kit.get_channel("text") is None and kit.get_channel("ai") is None
        second = _text_session(kit)  # no ChannelAlreadyRegisteredError
        register_tool_intents(second, {})  # no "hook already registered"
        assert kit.get_channel("ai") is not None
    finally:
        await kit.close()


async def test_a_session_left_on_the_kit_would_refuse_the_next_one() -> None:
    """Nothing doubles silently: what a session left behind refuses the next
    registration of its id or name, loud, rather than firing twice."""
    from roomkit import ChannelAlreadyRegisteredError

    kit = RoomKit()
    try:
        first = SessionKit(kit)
        register_tool_intents(first, {})
        with pytest.raises(ValueError, match="session:tool_intent"):
            register_tool_intents(SessionKit(kit), {})
        first.register_channel(WebSocketChannel("text"))
        with pytest.raises(ChannelAlreadyRegisteredError):
            SessionKit(kit).register_channel(WebSocketChannel("text"))
    finally:
        await kit.close()


async def test_the_sessions_hooks_leave_with_it_and_nothing_else_does() -> None:
    kit = RoomKit()
    try:
        session = SessionKit(kit)

        @session.hook(HookTrigger.BEFORE_BROADCAST)
        async def _gate(_event, _context):
            return HookResult.allow()

        @kit.hook(HookTrigger.BEFORE_BROADCAST, name="the_apps")
        async def _apps(_event, _context):
            return HookResult.allow()

        kit.register_channel(WebSocketChannel("desktop"))  # the kit's, not the session's

        await session.detach()

        assert not kit.hook_engine.remove_global_hook("session:gate")
        assert kit.hook_engine.remove_global_hook("the_apps")
        assert kit.get_channel("desktop") is not None
    finally:
        await kit.close()


async def test_an_ended_session_attaches_nothing_more(tmp_path) -> None:
    from roomkit_assistant.desktop_events import FolderEventSource

    kit = RoomKit()
    try:
        session = SessionKit(kit)
        await session.detach()

        with pytest.raises(RuntimeError, match="session has ended"):
            session.register_channel(WebSocketChannel("text"))
        with pytest.raises(RuntimeError, match="session has ended"):
            session.hook(HookTrigger.BEFORE_BROADCAST)(lambda _e, _c: None)
        with pytest.raises(RuntimeError, match="session has ended"):
            await session.attach_source("desktop", FolderEventSource(tmp_path))
        assert kit.list_sources() == {}
    finally:
        await kit.close()


async def test_the_next_session_sets_background_work_up_again() -> None:
    kit = RoomKit()
    try:
        first = _text_session(kit)
        first.setup_background(kit.get_channel("ai"))
        await first.detach()

        second = _text_session(kit)
        second.setup_background(kit.get_channel("ai"))  # no "already called"
    finally:
        await kit.close()


async def test_background_work_is_set_up_for_the_sessions_own_agent_only() -> None:
    kit = RoomKit()
    try:
        kit.register_channel(AIChannel("ai", provider=MockAIProvider()))
        with pytest.raises(ValueError, match="not a channel of this session"):
            SessionKit(kit).setup_background("ai")
    finally:
        await kit.close()


class _Endless(AIProvider):
    """A worker whose task runs until something stops it."""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.cancelled = False

    @property
    def model_name(self) -> str:
        return "endless"

    async def generate(self, context) -> AIResponse:
        self.started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        return AIResponse(content="never")


async def test_a_background_task_ends_with_its_session() -> None:
    """As with a kit per session: the work the session started stops with it,
    and the kit, still open, runs the next session."""
    kit = RoomKit()
    try:
        session = SessionKit(kit)
        session.register_channel(SMSChannel("sms", provider=MockSMSProvider()))
        session.register_channel(AIChannel("ai", provider=MockAIProvider(responses=["Done."])))
        worker = _Endless()
        session.register_channel(AIChannel("background", provider=worker))
        session.setup_background(kit.get_channel("ai"), worker="background")
        await kit.create_room(room_id="main")
        await kit.attach_channel("main", "sms")
        await kit.attach_channel("main", "ai", category=ChannelCategory.INTELLIGENCE)
        task = await kit.start_task("main", "ai", "Summarize this week's mails")
        await asyncio.wait_for(worker.started.wait(), 3)

        await session.detach()

        result = await task.wait(timeout=3)
        assert result.status == TaskStatus.CANCELLED
        assert worker.cancelled
        assert kit.get_channel("background") is None
    finally:
        await kit.close()


async def test_a_task_tracked_by_the_session_is_cancelled_at_its_end() -> None:
    """The ids come from ON_TASK_DELEGATED: roomkit lists a room's tasks to a
    turn, not to its host."""
    kit = RoomKit()
    try:
        session = SessionKit(kit)
        session.register_channel(SMSChannel("sms", provider=MockSMSProvider()))
        worker = _Endless()
        session.register_channel(AIChannel("ai", provider=worker))
        session.setup_background(kit.get_channel("ai"))  # the agent does its own work
        ended: list[str] = []

        @kit.hook(HookTrigger.ON_TASK_COMPLETED, HookExecution.ASYNC, name="the_apps_record")
        async def _ended(event, _context):
            ended.append(str(event.metadata.get("task_status", "")))

        await kit.create_room(room_id="main")
        await kit.attach_channel("main", "sms")
        await kit.attach_channel("main", "ai", category=ChannelCategory.INTELLIGENCE)
        task = await kit.start_task("main", "ai", "Look it up")
        await asyncio.wait_for(worker.started.wait(), 3)
        await until(lambda: bool(session._tasks))

        await session.detach()

        assert (await task.wait(timeout=3)).status == TaskStatus.CANCELLED
        await until(lambda: len(ended) == 1)
    finally:
        await kit.close()


async def test_a_voice_session_after_another_shows_each_line_once() -> None:
    """Two Voice Channel sessions on one kit (stop then start, another
    conversation): the chat shows each user line and each reply once."""
    kit = RoomKit()
    engine = FakeEngine()
    try:
        for said in ("First words", "Second words"):
            session = SessionKit(kit)
            vc = await open_session(
                tts=MockTTSProvider(),
                reply=["Sure."],
                transcripts=[said],
                engine=engine,
                session_kit=session,
            )
            assert vc.kit is kit
            await vc.speak()
            await until(lambda said=said: (said, "") in engine.finals("user"))
            await until(lambda: len(engine.finals("assistant")) == len(engine.finals("user")))
            await session.detach()

        assert engine.finals("user") == [("First words", ""), ("Second words", "")]
        assert [text for text, _ in engine.finals("assistant")] == ["Sure.", "Sure."]
        assert kit.get_channel("voice") is None and kit.get_channel("ai") is None
    finally:
        await kit.close()


async def test_a_source_attached_as_the_session_ends_is_taken_off() -> None:
    """The session ended while the kit attached its source: the source is
    detached once attached, not left on the kit for the next session."""

    class SlowKit:
        def __init__(self) -> None:
            self.release = asyncio.Event()
            self.sources: list[str] = []

        async def attach_source(self, channel_id, _source, **_options):
            await self.release.wait()
            self.sources.append(channel_id)

        async def detach_source(self, channel_id):
            if channel_id in self.sources:
                self.sources.remove(channel_id)

    kit = SlowKit()
    session = SessionKit(kit)
    attaching = asyncio.ensure_future(session.attach_source("desktop", object()))
    await asyncio.sleep(0)  # under way, inside the kit's attach

    await session.detach()
    kit.release.set()
    await attaching

    assert kit.sources == []


async def test_the_engines_voice_channel_sessions_follow_each_other_on_one_kit(qapp, monkeypatch):
    """The engine's own Voice Channel start and cleanup, three times
    (another conversation, back to the first): its hooks, tool intents,
    agent hooks and background work set up each time, nothing left on the
    kit of the session before."""
    from unittest.mock import AsyncMock

    from roomkit import VoiceChannel
    from roomkit.voice.backends import MockVoiceBackend

    from roomkit_assistant.engine import Engine
    from roomkit_assistant.settings import _DEFAULTS
    from roomkit_assistant.toolset import ToolSet

    async def tools(_settings, _provider):
        builtin = [{"name": "get_current_time", "description": "Time.", "parameters": {}}]
        return ToolSet(builtin=builtin, cli=[], mcp=[]), None

    engine = Engine()
    monkeypatch.setattr(engine, "_load_vc_tools", tools)
    monkeypatch.setattr(engine, "_finalize_event_loop", AsyncMock())  # pytest's loop
    settings = {
        **_DEFAULTS,
        "vc_llm_provider": "anthropic",
        "vc_background": True,
        "conversation_memory": False,
    }
    kits, names = set(), []
    try:
        for room in ("first", "second", "first"):
            engine._room_id = room
            ai, _, _ = await engine._build_vc_ai_channel(
                settings, MockAIProvider(responses=["Ok."]), "anthropic", "Be brief."
            )
            voice = VoiceChannel("voice", backend=MockVoiceBackend())
            await engine._open_vc_room(settings, voice, ai, None, "anthropic")
            kit = engine._kit
            kits.add(id(kit))
            names = list(engine._session_kit._hooks)

            await engine._cleanup()

            assert engine._session_kit is None
            assert kit.get_channel("voice") is None and kit.get_channel("ai") is None
            assert not any(kit.hook_engine.remove_global_hook(name) for name in names)
        assert len(kits) == 1
        assert "session:on_user_transcription" in names and "session:tool_intent" in names
        assert "session:task_delegated" in names  # the background work's
    finally:
        if engine._cleanup_monitor_task is not None:
            engine._cleanup_monitor_task.cancel()
        await engine.shutdown()
