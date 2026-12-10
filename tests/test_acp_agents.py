"""Delegate through the model's tool and a real ACP stdio connection."""

import asyncio
import json
import sys
from dataclasses import asdict

import pytest
from roomkit import ChannelCategory, InboundMessage, RoomKit, TextContent, WebSocketChannel
from roomkit.channels import AIChannel
from roomkit.providers.ai import AIResponse, AIToolCall, MockAIProvider

from roomkit_assistant.acp_agents import ACPAgents
from roomkit_assistant.acp_projects import ACPProject
from roomkit_assistant.session_kit import SessionKit

# A peer that pauses for permission. This keeps the hangup, and the point at
# which the result is returned, deterministic without an account or a model.
PEER = """
import json
import sys

def send(message):
    print(json.dumps({"jsonrpc": "2.0", **message}), flush=True)

for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get("method")
    if method == "initialize":
        send({"id": msg["id"], "result": {"protocolVersion": 1, "agentCapabilities": {}}})
    elif method == "session/new":
        send({"id": msg["id"], "result": {"sessionId": "project-session"}})
    elif method == "session/prompt":
        prompt = msg["id"]
        send({"id": "question", "method": "session/request_permission", "params": {
            "sessionId": "project-session",
            "toolCall": {"toolCallId": "edit", "title": "Edit README",
            "rawInput": {"path": "README.md"}}, "options": [
            {"optionId": "allow", "name": "Allow", "kind": "allow_once"},
            {"optionId": "deny", "name": "Deny", "kind": "reject_once"}]}})
    elif msg.get("id") == "question":
        answer = msg["result"]["outcome"]["optionId"]
        send({"method": "session/update", "params": {"sessionId": "project-session", "update": {
            "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": answer}}}})
        send({"id": prompt, "result": {"stopReason": "end_turn"}})
"""


@pytest.mark.parametrize("allow", [True, False])
async def test_delegation_returns_to_its_room_after_hangup(tmp_path, monkeypatch, allow):
    script = tmp_path / "peer.py"
    script.write_text(PEER)
    project = ACPProject("roomkit-code", "Checkout", str(tmp_path))
    monkeypatch.setattr(ACPProject, "command", lambda self: [sys.executable, str(script)])
    kit = RoomKit()
    questions = asyncio.Queue()
    results = asyncio.Queue()
    workers = ACPAgents(kit, questions.put_nowait, lambda *args: results.put_nowait(args))
    try:
        session = SessionKit(kit)
        session.acp = workers
        session.projects = await workers.configure([project], pytest.fail)
        call = AIToolCall(
            id="delegate",
            name="delegate_task",
            arguments={"agent": project.channel_id, "task": "Review the README"},
        )
        model = MockAIProvider(
            ai_responses=[
                AIResponse(content="", tool_calls=[call]),
                AIResponse(content="On it."),
            ]
        )
        ai = AIChannel("ai", provider=model)
        session.register_channel(ai)
        session.register_channel(WebSocketChannel("text"))
        await kit.create_room(room_id="original")
        await kit.attach_channel("original", "text")
        await kit.attach_channel("original", "ai", category=ChannelCategory.INTELLIGENCE)
        session.setup_background(ai)
        session.setup_acp(ai, "original")
        await kit.process_inbound(
            InboundMessage(
                channel_id="text", sender_id="person", content=TextContent(body="Review this")
            ),
            room_id="original",
        )
        request = await asyncio.wait_for(questions.get(), 5)
        assert request.project == project and request.arguments == {"path": "README.md"}
        assert workers.running
        await session.detach()
        assert not request.future.done()
        assert await workers.configure([], pytest.fail) == []
        assert kit.get_channel(project.channel_id) is not None
        next_model = MockAIProvider()
        next_session = SessionKit(kit)
        next_session.register_channel(AIChannel("ai", provider=next_model))
        await kit.create_room(room_id="other")
        await kit.attach_channel("other", "ai", category=ChannelCategory.INTELLIGENCE)
        request.answer(allow)
        room, label, status, output = await asyncio.wait_for(results.get(), 5)
        assert (room, label, status, output) == (
            "original",
            project.label,
            "completed",
            "allow" if allow else "deny",
        )
        assert not next_model.calls
        assert not workers.running
        await workers.configure([], pytest.fail)
        assert kit.get_channel(project.channel_id) is None
        await next_session.detach()
    finally:
        await kit.close()


async def test_realtime_can_delegate_check_and_cancel_a_project(qapp, tmp_path, monkeypatch):
    from roomkit import RealtimeVoiceChannel
    from roomkit.voice.realtime import MockRealtimeProvider, MockRealtimeTransport
    from vc_harness import until

    from roomkit_assistant.engine import Engine

    script = tmp_path / "peer.py"
    script.write_text(PEER)
    project = ACPProject("roomkit-code", "Docs", str(tmp_path))
    monkeypatch.setattr(ACPProject, "command", lambda self: [sys.executable, str(script)])
    engine = Engine()
    provider = MockRealtimeProvider()
    questions = asyncio.Queue()
    results = asyncio.Queue()
    engine.acp_permission.connect(questions.put_nowait)
    engine.acp_result.connect(lambda *args: results.put_nowait(args))

    async def call(name, args):
        await provider.simulate_tool_call(voice, name, name, args)
        await until(lambda: any(row[1] == name for row in provider.tool_results))
        return json.loads(next(row[2] for row in provider.tool_results if row[1] == name))

    try:
        voice = await engine._start_session(
            RoomKit,
            RealtimeVoiceChannel,
            provider,
            MockRealtimeTransport(),
            "",
            "mock",
            24000,
            [],
            engine._handle_tool_call,
            settings={"conversation_memory": False, "acp_projects": json.dumps([asdict(project)])},
        )
        created = await call(
            "delegate_task", {"agent": project.channel_id, "task": "Check the docs"}
        )
        task_id = created["task_id"]
        approval = await asyncio.wait_for(questions.get(), 5)
        status = await call("task_status", {"task_id": task_id})
        assert task_id in json.dumps(status)
        await call("cancel_task", {"task_id": task_id})
        room, _, state, _ = await asyncio.wait_for(results.get(), 5)
        assert room == engine._room_id and state == "cancelled"
        assert approval.future.cancelled()
    finally:
        await engine._cleanup()
        await engine.shutdown()


@pytest.mark.parametrize("persistent", [True, False])
def test_result_is_saved_in_the_originating_conversation(qtbot, persistent):
    from roomkit_assistant.conversations import ConversationStore
    from roomkit_assistant.widgets.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    history = window._history
    origin, _ = history.prepare({"conversation_memory": persistent})
    window._chat.add_transcription("Check my project", "user", True)
    history.new()
    active, _ = history.prepare({"conversation_memory": True})
    window._engine.acp_result.emit(origin, "Docs", "completed", "One typo.")
    assert active != origin
    assert window._chat.snapshot() == []
    assert history.store.get(origin).entries[-1]["text"] == "Docs — completed\n\nOne typo."
    assert (ConversationStore().get(origin) is not None) == persistent
    history.select(origin)
    assert "One typo." in window._chat.snapshot()[-1]["text"]


@pytest.mark.parametrize("mode", ["voice_channel", "text"])
async def test_project_is_offered_in_the_conversation_model_turn(
    qapp, tmp_path, monkeypatch, mode
):
    from unittest.mock import AsyncMock

    from roomkit import VoiceChannel
    from roomkit.voice.backends import MockVoiceBackend

    from roomkit_assistant.engine import Engine
    from roomkit_assistant.settings import _DEFAULTS
    from roomkit_assistant.toolset import ToolSet

    project = ACPProject("roomkit-code", "Manual", str(tmp_path))
    monkeypatch.setattr(ACPProject, "command", lambda self: [sys.executable])
    model = MockAIProvider(responses=["Hello"])
    engine = Engine()
    settings = {
        **_DEFAULTS,
        "conversation_memory": False,
        "vc_llm_provider": "anthropic",
        "anthropic_api_key": "test",
        "acp_projects": json.dumps([asdict(project)]),
    }
    monkeypatch.setattr(
        engine, "_load_vc_tools", AsyncMock(return_value=(ToolSet([], [], []), None))
    )
    monkeypatch.setattr(engine, "_finalize_event_loop", AsyncMock())
    try:
        if mode == "text":
            monkeypatch.setattr(
                "roomkit_assistant.engine_text.create_ai_provider", lambda *a, **kw: model
            )
            await engine.start(settings, text="Hello")
        else:
            ai, _, _ = await engine._build_vc_ai_channel(settings, model, "anthropic", "Be brief.")
            voice = VoiceChannel("voice", backend=MockVoiceBackend())
            await engine._open_vc_room(settings, voice, ai, None, "anthropic")
            await engine._kit.process_inbound(
                InboundMessage(
                    channel_id="voice", sender_id="person", content=TextContent(body="Hello")
                ),
                room_id=engine._room_id,
            )
        tools = {tool.name: tool for tool in model.calls[0].tools}
        assert {"delegate_task", "task_status", "cancel_task"} <= tools.keys()
        assert project.label in tools["delegate_task"].description
        assert tools["delegate_task"].parameters["properties"]["agent"]["enum"] == [
            project.channel_id
        ]
    finally:
        await engine._cleanup()
        await engine.shutdown()


async def test_settings_project_and_permission_card_follow_user_choices(qtbot, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QDialogButtonBox, QPushButton

    from roomkit_assistant.acp_agents import ACPPermission
    from roomkit_assistant.acp_projects import acp_projects
    from roomkit_assistant.widgets.acp_permission import ACPPermissions
    from roomkit_assistant.widgets.settings.acp_page import ACPPage, _ProjectDialog

    page = ACPPage({})
    qtbot.addWidget(page)
    page.catalog.add_requested.emit()
    dialog = page.findChild(_ProjectDialog)
    assert dialog.agent.currentText() == "roomkit-code"
    dialog.name.setText("Guide")
    dialog.folder.setText(str(tmp_path))
    qtbot.mouseClick(
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Save), Qt.LeftButton
    )
    (project,) = acp_projects(page.get_settings())
    assert project == ACPProject("roomkit-code", "Guide", str(tmp_path))
    cards = ACPPermissions()
    qtbot.addWidget(cards)
    requests = [
        ACPPermission(project, name, {}, asyncio.get_running_loop().create_future())
        for name in ("First edit", "Another edit")
    ]
    for request in requests:
        cards.ask(request)
    for request, choice in zip(requests, ("Deny", "Allow"), strict=True):
        button = next(
            b for b in cards.currentWidget().findChildren(QPushButton) if b.text() == choice
        )
        qtbot.mouseClick(button, Qt.LeftButton)
        assert await request.future == (choice == "Allow")
        await asyncio.sleep(0)
    assert cards.isHidden()
