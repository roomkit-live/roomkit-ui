"""Real RoomKit sessions, scripted desktop events. Never inspect the test desktop."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from roomkit import VoiceChannel
from roomkit.models import InboundMessage, TextContent
from roomkit.providers.ai import MockAIProvider
from roomkit.voice.backends import MockVoiceBackend
from roomkit.voice.realtime import MockRealtimeProvider, MockRealtimeTransport
from test_engine_text import SETTINGS, TestProvider
from test_engine_text import setup_text as setup_text

from roomkit_assistant import desktop_context as desktop
from roomkit_assistant.engine import Engine
from roomkit_assistant.engine_realtime import _RealtimeMedia
from roomkit_assistant.engine_state import EngineState
from roomkit_assistant.toolset import ToolSet
from roomkit_assistant.widgets.main_window import MainWindow

CHROME = "com.google.Chrome"
ITERM = "com.googlecode.iterm2"
GOOGLE = "www.google.com"
SHARE = {
    **SETTINGS,
    desktop.ENABLED: True,
    desktop.APPLICATIONS: f"{ITERM}, {CHROME}",
    desktop.DOMAINS: "google.com, WWW.google.com",
    desktop.TERMINAL_KEYS: False,
    desktop.BROWSER_KEYS: True,
}
TYPING = {"application": CHROME, "domain": GOOGLE}


class Events:
    def __init__(self):
        self.events = asyncio.Queue()
        self.closed = False

    async def __aiter__(self):
        while (item := await self.events.get()) is not None:
            if isinstance(item, Exception):
                raise item
            yield item
            self.events.task_done()

    async def send(self, kind, app, domain=None, **extra):
        self.events.put_nowait(dict(kind=kind, application=app, domain=domain, **extra))
        await asyncio.wait_for(self.events.join(), 2)

    async def type_on_google(self):
        await self.send("foreground_changed", ITERM)
        await self.send("foreground_changed", CHROME)
        await self.send("domain_changed", CHROME, GOOGLE)
        await self.send("keyboard_activity", CHROME, GOOGLE, text="sensitive")
        await self.send("foreground_changed", ITERM)

    def close(self):
        self.closed = True
        self.events.put_nowait(None)


@pytest.fixture
def sources(monkeypatch):
    opened = []

    def source(applications, *, domains, keyboard_activity):
        events = Events()
        opened.append((events, applications, domains, keyboard_activity, False))
        return events

    def browser(applications, *, domains, keyboard_activity):
        events = Events()
        opened.append((events, applications, domains, keyboard_activity, True))
        return events

    source.with_browser_keyboard_activity = browser
    monkeypatch.setattr(desktop, "DesktopContextSource", source)
    monkeypatch.setattr(desktop, "SUPPORTED", True)
    return opened


@pytest.mark.parametrize(
    "overrides",
    [
        {desktop.ENABLED: False},
        {desktop.ENABLED: "false"},
        {desktop.APPLICATIONS: ""},
        {desktop.APPLICATIONS: "*"},
        {desktop.APPLICATIONS: ",".join(f"org.test{i}" for i in range(65))},
        {desktop.DOMAINS: "https://google.com/search?q=private"},
        {desktop.DOMAINS: "*.google.com"},
        {desktop.DOMAINS: ""},
        {"disabled_tools": json.dumps([desktop.TOOL_NAME])},
    ],
)
def test_disabled_or_invalid_context_is_never_opened(sources, overrides):
    assert desktop.DesktopContext.for_session({**SHARE, **overrides}, realtime=True) is None
    assert not sources


def test_unsupported_platform_keeps_saved_settings_inactive(sources, monkeypatch):
    monkeypatch.setattr(desktop, "SUPPORTED", False)
    assert desktop.DesktopContext.for_session(SHARE, realtime=False) is None


async def test_text_reads_last_shared_typing_once_per_turn_and_can_revoke_it(
    sources, setup_text, qtbot, caplog
):
    window = MainWindow()
    qtbot.addWidget(window)
    provider = TestProvider()
    engine = setup_text(provider, window._engine)
    stop = window._info_bar.stop_sharing
    assert stop.isHidden() and not sources
    await engine.start(SHARE, text="Hello", conversation_id="chat")
    assert engine.state == EngineState.READY and not stop.isHidden()
    ((events, apps, domains, terminal, browser),) = sources
    assert apps == [ITERM, CHROME] and domains == ["google.com", GOOGLE]
    assert browser and not terminal

    await events.type_on_google()
    # The assistant itself is outside the allowlist when the user types the question.
    await events.send("foreground_changed", None)
    assert len(provider.contexts) == 1
    await engine.start(SHARE, text="Where was I typing?", conversation_id="chat")
    assert len(sources) == 1
    turn = provider.contexts[-1]
    assert turn.system_prompt.startswith(SETTINGS["system_prompt"])
    assert json.loads(turn.system_prompt.splitlines()[-1]) == {
        "foreground": None,
        "last_keyboard_activity": TYPING,
    }
    assert "sensitive" not in turn.system_prompt and GOOGLE not in str(turn.messages)
    assert GOOGLE not in str(await engine._kit.store.list_events("chat"))
    assert GOOGLE not in caplog.text

    stop.click()
    assert events.closed and stop.isHidden()
    await engine.start(SHARE, text="Now?", conversation_id="chat")
    assert len(sources) == 1 and GOOGLE not in provider.contexts[-1].system_prompt
    await engine.start(SHARE, text="New chat", conversation_id="other")
    assert len(sources) == 2 and GOOGLE not in provider.contexts[-1].system_prompt
    await engine.stop()
    assert sources[-1][0].closed and stop.isHidden()


async def test_clears_disallowed_and_expired_observations(sources, setup_text, monkeypatch):
    monkeypatch.setattr(desktop, "RECENT_SECONDS", 0.05)
    engine = setup_text(TestProvider())
    await engine.start(SHARE, text="Start")
    events = sources[0][0]
    context = engine._desktop_context
    await events.send("foreground_changed", ITERM)
    await events.send("keyboard_activity", ITERM)
    assert json.loads(context.snapshot())["last_keyboard_activity"] is None
    await events.send("foreground_changed", CHROME, "unknown.example")
    await events.send("keyboard_activity", CHROME, "unknown.example")
    assert json.loads(context.snapshot()) == {
        "foreground": {"application": CHROME},
        "last_keyboard_activity": None,
    }
    await events.send("domain_changed", CHROME, GOOGLE)
    await events.send("domain_changed", CHROME, None)
    assert GOOGLE not in context.snapshot()
    await events.type_on_google()
    assert json.loads(context.snapshot())["last_keyboard_activity"] == TYPING
    await asyncio.sleep(0.08)
    assert json.loads(context.snapshot()) == {
        "foreground": {"application": ITERM},
        "last_keyboard_activity": None,
    }
    await events.send("foreground_changed", "com.private.app")
    assert json.loads(context.snapshot())["foreground"] is None


async def test_source_failure_clears_data_without_failing_the_chat(sources, setup_text, caplog):
    provider = TestProvider()
    engine = setup_text(provider)
    notices = []
    engine.session_notice.connect(notices.append)
    settings = {**SHARE, desktop.TERMINAL_KEYS: True, desktop.BROWSER_KEYS: False}
    await engine.start(settings, text="Hi", conversation_id="chat")
    events, _, _, terminal, browser = sources[0]
    assert terminal and not browser
    await events.send("foreground_changed", ITERM)
    await events.send("keyboard_activity", ITERM)
    assert ITERM in engine._desktop_context.snapshot()
    await events.send("foreground_changed", CHROME)
    await events.send("keyboard_activity", CHROME)
    assert json.loads(engine._desktop_context.snapshot())["last_keyboard_activity"] == {
        "application": ITERM
    }
    events.events.put_nowait(RuntimeError("private raw data"))
    async with asyncio.timeout(2):
        while not events.closed:
            await asyncio.sleep(0)
    assert notices and "private raw data" not in str(notices) + caplog.text
    await engine.start(settings, text="Next", conversation_id="chat")
    assert ITERM not in provider.contexts[-1].system_prompt and len(sources) == 1


@pytest.fixture
async def voice(qapp, monkeypatch):
    engine = Engine()
    monkeypatch.setattr(engine, "_finalize_event_loop", AsyncMock())
    yield engine
    await engine.shutdown()


async def test_voice_channel_uses_the_current_room_and_keeps_the_speaker_note(
    sources, voice, monkeypatch
):
    model = MockAIProvider(responses=["Okay."])
    monkeypatch.setattr(
        voice, "_load_vc_tools", AsyncMock(return_value=(ToolSet([], [], []), None))
    )

    async def start(settings):
        voice._speakers = SimpleNamespace(prompt_note=lambda: "Speaker A is Alex.")
        ai, _, _ = await voice._build_vc_ai_channel(settings, model, "anthropic", "Be brief.")
        voice._ai_channel = ai
        channel = VoiceChannel("voice", backend=MockVoiceBackend())
        await voice._open_vc_room(settings, channel, ai, None, "anthropic")
        voice._session = await voice._kit.join(voice._room_id, "voice", participant_id="user")
        voice._enter_active()

    monkeypatch.setattr(voice, "_start_voice_channel", start)
    await voice.start({**SHARE, "conversation_mode": "voice_channel"})
    await sources[0][0].type_on_google()
    assert not model.calls
    voice._ai_channel.set_system_prompt("Stay concise.")
    await voice._kit.process_inbound(
        InboundMessage(
            channel_id="voice", sender_id="user", content=TextContent(body="Where was I typing?")
        ),
        room_id=voice._room_id,
    )
    prompt = model.calls[-1].system_prompt
    assert "Stay concise." in prompt and "Speaker A is Alex." in prompt
    assert json.loads(prompt.splitlines()[-1]) == {
        "foreground": {"application": ITERM},
        "last_keyboard_activity": TYPING,
    }
    provide = voice._conversation_turn_config(ToolSet([], [], []))
    for room in (
        SimpleNamespace(id="other", metadata={}),
        SimpleNamespace(id=voice._room_id, metadata={"task_id": "task"}),
    ):
        task = await provide(None, SimpleNamespace(room=room))
        assert GOOGLE not in (task.system_prompt or "")
    await voice.stop()
    assert sources[0][0].closed


@pytest.mark.parametrize("joined", [False, True])
async def test_realtime_reads_on_demand_only_in_the_current_private_session(
    sources, voice, monkeypatch, joined
):
    provider = MockRealtimeProvider()
    media = _RealtimeMedia(provider, "test", "test", MockRealtimeTransport(), None, None, 24000)
    monkeypatch.setattr(voice, "_build_realtime_media", lambda *args: media)
    monkeypatch.setattr(voice, "_open_file_and_web_tools", AsyncMock(return_value=[]))
    monkeypatch.setattr("roomkit_assistant.engine.desktop_tools", lambda: [])
    monkeypatch.setattr(
        "roomkit_assistant.call_mode.find_call", lambda _: [("call", "Call")] if joined else []
    )
    results = []
    voice.tool_finished.connect(results.append)
    await voice.start({**SHARE, "provider": "gemini", "tool_search_mode": "off"})
    assert voice.state == EngineState.ACTIVE
    tools = next(c.args["tools"] for c in provider.calls if c.method == "connect")
    offered = {tool["name"] for tool in tools}
    if joined:
        assert desktop.TOOL_NAME not in offered and not sources
        return
    assert desktop.TOOL_NAME in offered
    await sources[0][0].type_on_google()
    assert not provider.injected_texts and not provider.tool_results
    assert GOOGLE not in await voice._dispatch_tool_call(desktop.TOOL_NAME, {})

    async def ask(call):
        await provider.simulate_tool_call(voice._session, call, desktop.TOOL_NAME, {})
        async with asyncio.timeout(3):
            while not any(item[1] == call for item in provider.tool_results):
                await asyncio.sleep(0)

    await ask("one")
    assert json.loads(provider.tool_results[-1][2])["last_keyboard_activity"] == TYPING
    assert results and GOOGLE not in str(results)
    assert GOOGLE not in str(await voice._kit.store.list_events(voice._room_id))
    voice.stop_desktop_sharing()
    await ask("two")
    assert GOOGLE not in provider.tool_results[-1][2]
