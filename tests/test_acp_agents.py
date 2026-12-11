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

model, effort, mode, collaboration = "test-model", "low", "ask", "default"

def options():
    efforts = ["low", "high"] if model == "other-model" else ["low"]
    return [
        {"id": "access", "name": "Permissions", "category": "mode", "type": "select",
         "currentValue": mode, "options": [{"value": m, "name": m} for m in ["ask", "plan"]]},
        {"id": "collaboration_mode", "name": "Collaboration", "type": "select",
         "currentValue": collaboration,
         "options": [{"value": c, "name": c} for c in ["default", "plan"]]},
        {"id": "engine", "name": "Model", "category": "model", "type": "select",
         "currentValue": model, "options": [{"group": "test", "name": "Test", "options": [
             {"value": value, "name": value} for value in ["test-model", "other-model"]]}]},
        {"id": "depth", "name": "Effort", "category": "thought_level", "type": "select",
         "currentValue": effort,
         "options": [{"value": value, "name": value} for value in efforts]},
    ]

def send(message):
    print(json.dumps({"jsonrpc": "2.0", **message}), flush=True)

for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get("method")
    if method == "initialize":
        send({"method": "auth/status_update", "params": {"state": "authenticated"}})
        send({"id": msg["id"], "result": {"protocolVersion": 1, "agentCapabilities": {}}})
    elif method == "session/new":
        send({"id": msg["id"], "result": {
            "sessionId": "project-session", "configOptions": options()}})
    elif method == "session/set_config_option":
        op = msg["params"]
        assert op["sessionId"] == "project-session"
        if op["configId"] == "access":
            mode = op["value"]
        elif op["configId"] == "collaboration_mode":
            collaboration = op["value"]
        elif op["configId"] == "engine":
            model, effort = op["value"], "low"
        else:
            assert op["configId"] == "depth" and model == "other-model"
            effort = op["value"]
        send({"id": msg["id"], "result": {"configOptions": options()}})
    elif method == "session/prompt":
        prompt = msg["id"]
        for update in (
            {"sessionUpdate": "tool_call", "toolCallId": "read", "title": "read",
             "rawInput": {"path": "guide/README.md"}, "status": "in_progress"},
            {"sessionUpdate": "tool_call_update", "toolCallId": "read", "status": "completed"},
        ):
            send({"method": "session/update", "params": {"sessionId": "project-session",
                  "update": update}})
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
async def test_delegation_returns_to_its_room_after_hangup(tmp_path, monkeypatch, allow, caplog):
    script = tmp_path / "peer.py"
    script.write_text(PEER)
    project = ACPProject("roomkit-code", "Checkout", str(tmp_path), "other-model", "high")
    monkeypatch.setattr(ACPProject, "command", lambda self: [sys.executable, str(script)])
    kit = RoomKit()
    questions = asyncio.Queue()
    results = asyncio.Queue()
    activity = []
    step_reported = asyncio.Event()

    def update(task):
        activity.append(task)
        if task.last_action == "read README.md":
            step_reported.set()

    progress = []
    workers = ACPAgents(
        kit,
        questions.put_nowait,
        lambda *args: results.put_nowait(args),
        update,
        lambda *args: progress.append(args),
    )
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
        assert request.task.model.name == "other-model"
        assert workers.models_in("original")[0]["model_at_start"] == "other-model"
        assert workers.models_in("original")[0]["effort_at_start"] == "high"
        assert "Unhandled error while handling notification" not in caplog.text
        assert workers.models_in("other") == []
        assert request.project == project and request.arguments == {"path": "README.md"}
        assert request.task.id == activity[0].id
        await asyncio.wait_for(step_reported.wait(), 5)
        assert request.task.room == "original"
        assert request.task.status == "running" and request.task.instruction == "Review the README"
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
        assert not progress
        assert not next_model.calls
        assert not workers.running
        assert workers.models_in("original")[0]["model_at_start"] == "other-model"
        assert activity[-1].id == request.task.id and activity[-1].status == "completed"
        assert activity[-1].output == output
        await workers.configure([], pytest.fail)
        assert kit.get_channel(project.channel_id) is None
        await next_session.detach()
    finally:
        await kit.close()


@pytest.mark.parametrize("cancel", [True, False])
async def test_realtime_returns_to_the_requesting_session(qapp, tmp_path, monkeypatch, cancel):
    from roomkit import RealtimeVoiceChannel
    from roomkit.voice.realtime import MockRealtimeProvider, MockRealtimeTransport
    from vc_harness import until

    from roomkit_assistant.acp_model import MODEL_TOOL
    from roomkit_assistant.engine import Engine
    from roomkit_assistant.hooks import register_realtime_hooks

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
    phases = []
    engine.summary_progress.connect(lambda *args: phases.append(args))

    async def call(name, args):
        await provider.simulate_tool_call(voice, name, name, args)
        await until(lambda: any(row[1] == name for row in provider.tool_results))
        return json.loads(next(row[2] for row in provider.tool_results if row[1] == name))

    try:
        transport = MockRealtimeTransport()
        voice = await engine._start_session(
            RoomKit,
            RealtimeVoiceChannel,
            provider,
            transport,
            "",
            "mock",
            24000,
            [MODEL_TOOL],
            engine._handle_tool_call,
            settings={"conversation_memory": False, "acp_projects": json.dumps([asdict(project)])},
        )
        transcripts = []
        engine.transcription.connect(lambda text, role, *_: transcripts.append((role, text)))
        register_realtime_hooks(engine._session_kit, engine)
        created = await call(
            "delegate_task", {"agent": project.channel_id, "task": "Check the docs"}
        )
        task_id = created["task_id"]
        approval = await asyncio.wait_for(questions.get(), 5)
        # Leave the permission open through another complete foreground exchange.
        packet = b"\x04\x01" * 480
        await transport.simulate_client_audio(voice, packet)
        await until(lambda: (voice.id, packet) in provider.sent_audio)
        await provider.simulate_transcription(voice, "Tu m’entends ?", "user", True)
        await provider.simulate_response_start(voice)
        await provider.simulate_audio(voice, packet)
        await provider.simulate_transcription(voice, "Oui.", "assistant", True)
        await provider.simulate_response_end(voice)
        await until(lambda: (voice.id, packet) in transport.sent_audio)
        await until(lambda: ("assistant", "Oui.") in transcripts)
        assert ("user", "Tu m’entends ?") in transcripts
        assert not approval.future.done()
        models = await call("coding_task_models", {})
        assert models[0]["model_at_start"] == "test-model"
        assert models[0]["task_id"] == task_id
        status = await call("task_status", {"task_id": task_id})
        assert task_id in json.dumps(status)
        if cancel:
            await call("cancel_task", {"task_id": task_id})
        else:
            approval.answer(True)
        room, _, state, _ = await asyncio.wait_for(results.get(), 5)
        assert room == engine._room_id and state == ("cancelled" if cancel else "completed")
        if cancel:
            assert approval.future.cancelled()
        else:
            assert not any("worker_output" in row[1] for row in provider.injected_texts)
            await provider.simulate_response_start(voice)
            await provider.simulate_response_end(voice)
            await until(lambda: any("worker_output" in row[1] for row in provider.injected_texts))
            await until(lambda: (room, task_id, "awaiting_voice") in phases)
            assert phases == [(room, task_id, "preparing"), (room, task_id, "awaiting_voice")]
            (injection,) = [row for row in provider.injected_texts if "worker_output" in row[1]]
            assert (
                injection[0] == voice.id and "allow" in injection[1] and injection[2] == "system"
            )
    finally:
        await engine._cleanup()
        await engine.shutdown()


@pytest.mark.parametrize("persistent", [True, False])
def test_result_is_saved_in_the_originating_conversation(qtbot, persistent):
    from roomkit_assistant.conversations import ConversationStore, conversation_context
    from roomkit_assistant.widgets.agent_result import AgentResultBubble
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
    entries = history.store.get(origin).entries
    assert entries[-1]["text"] == "Docs — completed"
    assert "Coding agent (Docs, completed): One typo." in conversation_context(entries)
    assert (ConversationStore().get(origin) is not None) == persistent
    history.select(origin)
    card = window._chat.findChild(AgentResultBubble)
    assert card.result.project == "Docs"
    assert card._label.isHidden()
    assert window._chat.snapshot()[-1]["task_status"] == "completed"


@pytest.mark.parametrize(
    "status, title",
    [("completed", "Task completed"), ("failed", "Task failed"), ("cancelled", "Task cancelled")],
)
def test_agent_result_card_in_a_live_reply_and_in_history(qtbot, status, title):
    from roomkit_assistant.acp_result import AgentResult
    from roomkit_assistant.widgets.agent_result import AgentResultBubble
    from roomkit_assistant.widgets.chat_view import ChatView

    chat = ChatView()
    qtbot.addWidget(chat)
    chat.add_text_reply("Working", False)
    result = AgentResult("roomkit-code · dev", status, "The folder is `/" + "abc" * 600 + "`.")
    chat.add_agent_result(result)
    chat.add_text_reply("Working on the next request.", True)
    card = chat.findChild(AgentResultBubble)
    assert card.accessibleName() == f"{title} · dev"
    assert card._label.isHidden() and "The folder" not in card._label.text()
    chat.resize(320, 480)
    chat.show()
    qtbot.waitUntil(lambda: chat.widget().width() == chat.viewport().width())
    assert chat.horizontalScrollBar().maximum() == 0
    entries = chat.snapshot()
    assert entries[0]["text"] == "Working on the next request."
    assert entries[1]["text"] == f"roomkit-code · dev — {status}"

    # The older assistant saved only a plain transcript. Match its precise heading.
    legacy = {
        k: v
        for k, v in entries[1].items()
        if k not in {"agent_project", "task_status", "agent_output"}
    }
    legacy["text"] += "\n\n" + result.output
    restored = ChatView()
    qtbot.addWidget(restored)
    restored.restore(
        [legacy, {"kind": "message", "role": "assistant", "text": "Review — completed"}]
    )
    (reopened,) = restored.findChildren(AgentResultBubble)
    assert reopened.result == result
    assert restored.snapshot()[0] == entries[1]
    assert "task_status" not in restored.snapshot()[1]


def test_empty_agent_result_is_just_a_status_header(qtbot):
    from roomkit_assistant.acp_result import AgentResult
    from roomkit_assistant.widgets.agent_result import AgentResultBubble
    from roomkit_assistant.widgets.chat_view import ChatView

    chat = ChatView()
    qtbot.addWidget(chat)
    chat.restore([AgentResult("dev", "completed", "").message()])
    card = chat.findChild(AgentResultBubble)
    assert card._label.isHidden() and card.accessibleName() == "Task completed · dev"


def test_summary_feedback_tracks_overlapping_reports_and_live_silence(qtbot):
    from roomkit_assistant.widgets.agent_result import SummaryIndicator

    indicator = SummaryIndicator()
    qtbot.addWidget(indicator)
    indicator.update_task("a", "preparing")
    indicator.update_task("b", "preparing")
    indicator.update_task("a", "finished")
    assert indicator.isVisible()
    indicator.update_task("b", "awaiting_voice")
    assert indicator.accessibleName() == "Waiting for the assistant to speak…"
    indicator.voice_audio(0.0)
    assert indicator.isVisible()
    indicator.update_task("c", "preparing")
    indicator.voice_audio(0.2)
    assert indicator.isVisible()  # The second report is still being prepared.
    indicator.update_task("c", "finished")
    assert indicator.isHidden()

    indicator._voice_timer.setInterval(1)
    indicator.update_task("d", "preparing")
    indicator.update_task("d", "awaiting_voice")
    qtbot.waitUntil(indicator.isHidden)
    indicator.update_task("e", "preparing")
    indicator.clear()
    indicator.update_task("e", "awaiting_voice")
    assert indicator.isHidden()


@pytest.mark.parametrize("streaming, interrupted", [(True, False), (False, False), (True, True)])
async def test_text_assistant_comments_on_the_worker_result_between_turns(
    qtbot, tmp_path, monkeypatch, streaming, interrupted
):
    from unittest.mock import AsyncMock

    from roomkit import HookResult, HookTrigger
    from vc_harness import until

    from roomkit_assistant.engine_state import EngineState
    from roomkit_assistant.settings import _DEFAULTS
    from roomkit_assistant.toolset import ToolSet
    from roomkit_assistant.widgets.main_window import MainWindow

    script = tmp_path / "peer.py"
    script.write_text(PEER)
    project = ACPProject("roomkit-code", "Docs", str(tmp_path))
    monkeypatch.setattr(ACPProject, "command", lambda self: [sys.executable, str(script)])
    call = AIToolCall(
        id="delegate",
        name="delegate_task",
        arguments={"agent": project.channel_id, "task": "Check the docs"},
    )
    ack, summary = "Je demande à Dev.", "La vérification de la documentation est terminée."
    model = MockAIProvider(
        streaming=streaming,
        ai_responses=[
            AIResponse(content="", tool_calls=[call]),
            AIResponse(content=ack),
            AIResponse(content=summary),
        ],
    )
    settings = {
        **_DEFAULTS,
        "conversation_memory": False,
        "vc_llm_provider": "anthropic",
        "anthropic_api_key": "test",
        "acp_projects": json.dumps([asdict(project)]),
    }
    window = MainWindow()
    qtbot.addWidget(window)
    room, _ = window._history.prepare(settings, typed=True)
    engine = window._engine
    monkeypatch.setattr(
        engine, "_load_vc_tools", AsyncMock(return_value=(ToolSet([], [], []), None))
    )
    monkeypatch.setattr(engine, "_finalize_event_loop", AsyncMock())
    monkeypatch.setattr("roomkit_assistant.engine_text.create_ai_provider", lambda *a, **kw: model)
    questions = asyncio.Queue()
    engine.acp_permission.connect(questions.put_nowait)
    try:
        await engine.start(settings, text="Vérifie la documentation", conversation_id=room)
        approval = await asyncio.wait_for(questions.get(), 5)
        assert engine.state == EngineState.READY
        indicator = window._summary_indicator
        assert indicator.isHidden()
        generating, release = asyncio.Event(), asyncio.Event()

        @engine._kit.hook(HookTrigger.BEFORE_AI_GENERATION)
        async def pause_summary(_event, _context):
            generating.set()
            await release.wait()
            return HookResult.block("Summary interrupted") if interrupted else HookResult.allow()

        approval.answer(True)
        try:
            await asyncio.wait_for(generating.wait(), 5)
            assert not indicator.isHidden()
            assert indicator.accessibleName() == "Assistant is preparing your summary…"
            assert summary not in [e["text"] for e in window._chat.snapshot()]
            assert engine.state == EngineState.READY
            window._chat.set_text_pending(True)
            window._chat.finish_text_turn()
            assert not indicator.isHidden()
        finally:
            release.set()
        await until(indicator.isHidden)
        if interrupted:
            assert summary not in [e["text"] for e in window._chat.snapshot()]
            return
        await until(lambda: summary in [e["text"] for e in window._chat.snapshot()])
        assert [e["text"] for e in window._chat.snapshot()] == [
            ack,
            f"{project.label} — completed",
            summary,
        ]
        assert "worker_output" in str(model.calls[-1].messages)
        assert "allow" in str(model.calls[-1].messages)
        assert "in your own words" in model.calls[-1].system_prompt
    finally:
        await engine.stop()
        await engine.shutdown()


async def test_voice_channel_speaks_the_assistants_comment_on_the_report(
    qapp, tmp_path, monkeypatch
):
    from unittest.mock import AsyncMock

    from roomkit import VoiceChannel
    from roomkit.voice.backends import MockVoiceBackend
    from vc_harness import StreamingInputTTS, until

    from roomkit_assistant.engine import Engine
    from roomkit_assistant.settings import _DEFAULTS
    from roomkit_assistant.toolset import ToolSet

    project = ACPProject("roomkit-code", "Docs", str(tmp_path))
    script = tmp_path / "peer.py"
    script.write_text(PEER)
    monkeypatch.setattr(ACPProject, "command", lambda self: [sys.executable, str(script)])
    engine = Engine()
    monkeypatch.setattr(engine, "_finalize_event_loop", AsyncMock())
    monkeypatch.setattr(
        engine, "_load_vc_tools", AsyncMock(return_value=(ToolSet([], [], []), None))
    )
    settings = {
        **_DEFAULTS,
        "conversation_memory": False,
        "acp_projects": json.dumps([asdict(project)]),
    }
    call = AIToolCall(
        id="delegate",
        name="delegate_task",
        arguments={"agent": project.channel_id, "task": "Check the docs"},
    )
    summary = "La documentation est à jour."
    model = MockAIProvider(
        streaming=True,
        ai_responses=[
            AIResponse(content="", tool_calls=[call]),
            AIResponse(content="Je vérifie."),
            AIResponse(content=summary),
        ],
    )
    tts = StreamingInputTTS()
    questions = asyncio.Queue()
    engine.acp_permission.connect(questions.put_nowait)
    try:
        ai, _, _ = await engine._build_vc_ai_channel(
            settings, model, "anthropic", engine._compose_session_prompt(settings)
        )
        backend = MockVoiceBackend()
        voice = VoiceChannel("voice", backend=backend, tts=tts)
        await engine._open_vc_room(settings, voice, ai, None, "anthropic")
        await engine._kit.join(engine._room_id, "voice", participant_id="user")
        await engine._kit.process_inbound(
            InboundMessage(
                channel_id="voice",
                sender_id="user",
                content=TextContent(body="Vérifie la documentation"),
            ),
            room_id=engine._room_id,
        )
        (await asyncio.wait_for(questions.get(), 5)).answer(True)
        await until(lambda: summary in " ".join(tts.spoken))
        assert "worker_output" in str(model.calls[-1].messages)
        assert "allow" not in " ".join(tts.spoken)
    finally:
        await engine._cleanup()
        await engine.shutdown()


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
    for request, choice in zip(requests, ("Deny", "Allow once"), strict=True):
        button = next(
            b for b in cards.currentWidget().findChildren(QPushButton) if b.text() == choice
        )
        qtbot.mouseClick(button, Qt.LeftButton)
        assert await request.future == (choice == "Allow once")
        await asyncio.sleep(0)
    assert cards.isHidden()


async def test_activity_board_tracks_concurrent_tasks_and_routes_approvals(qtbot):
    from dataclasses import replace

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel, QPlainTextEdit, QPushButton

    from roomkit_assistant.acp_agents import ACPPermission, ACPTask
    from roomkit_assistant.widgets.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    board = window._agent_activity
    window._header._history.click()
    window._history.drawer._activity.click()
    assert board.empty.isVisible()
    board.dismiss(immediate=True)

    project = ACPProject("roomkit-code", "dev", "/Users/test/dev")
    first = ACPTask("1", "room1", "child1", project, "Review Ovea")
    other = ACPTask("2", "room2", "child2", project, "Fix the docs")
    engine = window._engine
    engine.acp_activity.emit(first)
    link = window._activity_link
    qtbot.waitUntil(lambda: link.summary.text() == "Review Ovea" and link.isVisible())
    field = window._controls._surface.geometry()
    assert (link.x(), link.width()) == (field.x(), field.width())
    angle = link.indicator._angle
    qtbot.waitUntil(lambda: link.indicator._angle != angle)
    engine.acp_activity.emit(other)
    assert link.title.text() == "2 active tasks"
    engine.acp_activity.emit(replace(first, steps=1, last_action="read README.md"))
    assert board.table.topLevelItemCount() == 2
    assert "read README.md" in board.detail.toPlainText()
    requests = [
        ACPPermission(
            project,
            "Allow shell?",
            {"command": "git status"},
            asyncio.get_running_loop().create_future(),
            task,
        )
        for task in (first, other)
    ]
    engine.acp_permission.emit(requests[0])
    assert link.indicator._timer.isActive()  # The other task is still working.
    engine.acp_permission.emit(requests[1])
    assert not link.indicator._timer.isActive()
    link.click()
    qtbot.waitUntil(lambda: board.isVisible())
    row = board.table.topLevelItem(0)
    assert [row.text(i) for i in range(3)] == ["Fix the docs", "dev", "Needs approval"]
    board.table.setCurrentItem(row)
    assert board.review.isVisible()
    board.review.click()
    assert board.isHidden()
    card = window._acp_permissions.currentWidget()
    assert card.request is requests[1]
    assert card.findChild(QLabel, "approvalTitle").text() == "Run a terminal command?"
    source = card.findChild(QPlainTextEdit)
    assert source.isHidden() and source.document().isEmpty()
    card.findChild(QPushButton, "approvalDetails").click()
    assert source.isVisible() and "git status" in source.toPlainText()
    assert project.folder in source.toPlainText()
    card.findChild(QPushButton, "approvalDetails").click()
    assert source.isHidden() and not requests[1].future.done()
    card.findChild(QPushButton, "viewTask").click()
    assert board.isVisible() and board.table.currentItem() is row
    board.review.click()
    qtbot.mouseClick(card.findChild(QPushButton, "allowOnce"), Qt.LeftButton)
    await asyncio.sleep(0)
    assert requests[1].future.result() and not requests[0].future.done()
    assert row.text(2) == "Working"
    assert link.indicator._timer.isActive()
    engine.acp_activity.emit(replace(other, status="completed", output="One typo"))
    assert link.isHidden() and window._acp_permissions.isVisible()
    requests[0].future.cancel()
    await asyncio.sleep(0)
    assert link.isVisible() and link.indicator._timer.isActive()
    engine.acp_activity.emit(replace(first, status="failed", output="Folder unavailable"))
    assert window._activity_link.isHidden() and window._acp_permissions.isHidden()
    assert not link.indicator._timer.isActive()
    window._header._history.click()
    window._history.drawer._activity.click()
    assert "One typo" in board.detail.toPlainText() and row.text(2) == "Completed"
    board.table.setCurrentItem(board.table.topLevelItem(1))
    assert "Folder unavailable" in board.detail.toPlainText()
    board.forget(first.room)
    assert board.table.topLevelItemCount() == 1
    board.forget(other.room)
    assert board.empty.isVisible()


async def test_code_model_is_from_the_opened_session_and_agent(tmp_path, monkeypatch):
    import hashlib
    import os
    import sqlite3
    from types import SimpleNamespace

    from roomkit_assistant.acp_model import AgentModel, configure_session

    root = tmp_path / "state"
    monkeypatch.setenv("ROOMKIT_CODE_STATE_DIR", str(root))
    project = ACPProject("roomkit-code", "dev", str(tmp_path))
    opened = SimpleNamespace(config_options=[], session_id="observed")
    assert (await configure_session(project, None, opened)).model is None
    assert not root.exists()
    local = root / "projects" / hashlib.sha256(os.fsencode(tmp_path.resolve())).hexdigest()
    local.mkdir(parents=True)
    (root / "agents.json").write_text(
        json.dumps({"agents": {"a": {"label": "Uzu", "model": "new-default"}}})
    )
    with sqlite3.connect(local / "history.sqlite3") as db:
        db.executescript(
            "create table rooms(id, data); create table private_state(room_id, key, value);"
        )
        for sid, model in (("observed", "model-1"), ("other", "model-2")):
            db.execute(
                "insert into rooms values (?,?)",
                (sid, json.dumps({"metadata": {"_conversation_state": {"active_agent_id": "a"}}})),
            )
            db.execute(
                "insert into private_state values (?,?,?)",
                (
                    sid,
                    "roomkit_code:settings",
                    json.dumps({"agents": {"a": {"model": model}, "b": {"model": "other-agent"}}}),
                ),
            )
    assert (await configure_session(project, None, opened)).model == AgentModel("model-1", "Uzu")
    opened.session_id = "unknown"
    assert (await configure_session(project, None, opened)).model is None


async def test_project_model_controls_open_the_workspace_and_report_the_probe(
    qtbot, tmp_path, monkeypatch
):
    from unittest.mock import AsyncMock, Mock

    from PySide6.QtCore import QCoreApplication, QEvent, QProcess

    from roomkit_assistant.acp_model import AgentModel, SessionSettings
    from roomkit_assistant.widgets.settings.acp_page import ACPPage, _ProjectDialog

    project = ACPProject("roomkit-code", "dev", str(tmp_path))
    page = ACPPage({})
    qtbot.addWidget(page)
    editor = _ProjectDialog(project, page)
    qtbot.addWidget(editor)
    start = Mock(return_value=(True, 1))
    monkeypatch.setattr(ACPProject, "command", lambda self: ["/bin/roomkit-code", "--acp"])
    monkeypatch.setattr(
        "roomkit_assistant.widgets.settings.acp_page.agent_command",
        lambda _: ["/bin/roomkit-code"],
    )
    monkeypatch.setattr(QProcess, "startDetached", start)
    assert editor.choose_model.isHidden()
    discover = AsyncMock(return_value=SessionSettings(AgentModel("model-1", "Uzu"), {}))
    monkeypatch.setattr("roomkit_assistant.widgets.settings.acp_page.test_connection", discover)
    editor.show()
    qtbot.waitUntil(lambda: editor.task is not None)
    picker = editor.selectors["mode"]
    assert picker.isEnabled()
    picker.setCurrentIndex(picker.findData("plan"))
    picker.activated.emit(picker.currentIndex())
    await editor.task
    assert editor.project().mode == "plan" and picker.currentData() == "plan"
    assert "Uzu · model-1" in editor.feedback.text()
    assert editor.choose_model.isVisible()
    editor.choose_model.click()
    start.assert_called_once_with("/bin/roomkit-code", ["--gui", str(tmp_path)], str(tmp_path))
    discover.return_value = SessionSettings(AgentModel("model-2", "Uzu"), {})
    monkeypatch.setattr(editor, "isActiveWindow", lambda: True)
    QCoreApplication.sendEvent(editor, QEvent(QEvent.ActivationChange))
    qtbot.waitUntil(lambda: editor.task is not None)
    await editor.task
    assert "Uzu · model-2" in editor.feedback.text()
    editor.agent.setCurrentIndex(editor.agent.findData("codex"))
    assert editor.choose_model.isHidden()


async def test_project_selectors_follow_the_model_and_persist_confirmed_choices(
    qtbot, tmp_path, monkeypatch, caplog
):
    from dataclasses import replace

    from roomkit_assistant.acp_projects import acp_projects
    from roomkit_assistant.widgets.settings.acp_page import ACPPage, _ProjectDialog

    script = tmp_path / "peer.py"
    script.write_text(PEER)
    monkeypatch.setattr(ACPProject, "command", lambda self: [sys.executable, str(script)])
    monkeypatch.setattr(
        "roomkit_assistant.widgets.settings.acp_page.agent_command", lambda _: [sys.executable]
    )
    project = ACPProject("codex", "Test", str(tmp_path))
    page = ACPPage({"acp_projects": json.dumps([asdict(project)])})
    qtbot.addWidget(page)
    page._edit(0)
    dialog = page.findChild(_ProjectDialog)
    qtbot.waitUntil(lambda: dialog.task is not None)
    assert dialog.save_button.isEnabled()
    await dialog.task
    model, effort = dialog.selectors["model"], dialog.selectors["effort"]
    assert model.isVisible() and dialog.choose_model.isHidden()
    assert effort.findData("high") == -1
    for combo, value in (
        (dialog.selectors["mode"], "plan"),
        (dialog.selectors["collaboration_mode"], "plan"),
        (model, "other-model"),
        (effort, "high"),
    ):
        index = combo.findData(value)
        assert index > 0
        combo.setCurrentIndex(index)
        combo.activated.emit(index)
        assert not dialog.save_button.isEnabled()
        await dialog.task
    assert "Effort high" in dialog.feedback.text()
    dialog.save_button.click()
    (saved,) = acp_projects(page.get_settings())
    assert saved == replace(
        project, model="other-model", effort="high", mode="plan", collaboration_mode="plan"
    )
    assert saved.channel_id != project.channel_id
    assert "Unhandled error while handling notification" not in caplog.text

    page._edit(0)
    editor = next(item for item in page.findChildren(_ProjectDialog) if item.isVisible())
    qtbot.waitUntil(lambda: editor.task is not None)
    await editor.task
    assert editor.selectors["effort"].currentData() == "high"
    editor.selectors["model"].setCurrentIndex(0)
    editor.selectors["model"].activated.emit(0)
    await editor.task
    assert editor.project() == replace(project, mode="plan", collaboration_mode="plan")
    assert "agent default for effort" in editor.feedback.text()


async def test_worker_releases_an_unusable_session_before_prompting(tmp_path):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    from roomkit_assistant.acp_agents import _ProjectConnection

    peer = AsyncMock()
    peer.initialize.return_value = SimpleNamespace(
        agent_capabilities=SimpleNamespace(session_capabilities=SimpleNamespace(close={}))
    )
    peer.new_session.return_value = SimpleNamespace(session_id="unused", config_options=[])
    worker = _ProjectConnection(peer, ACPProject("codex", "dev", str(tmp_path), "retired"), Mock())
    await worker.initialize(protocol_version=1)
    with pytest.raises(ValueError, match="retired"):
        await worker.new_session(cwd=str(tmp_path))
    peer.close_session.assert_awaited_once_with(session_id="unused")
    peer.prompt.assert_not_awaited()


async def test_automatic_discovery_uses_only_the_current_agent_and_folder(
    qtbot, tmp_path, monkeypatch
):
    from roomkit_assistant.acp_model import AgentModel, SessionSettings
    from roomkit_assistant.widgets.settings import acp_page

    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    release = asyncio.Event()
    started = asyncio.Event()
    calls = []

    async def discover(project):
        calls.append((project.agent, project.folder))
        if project.folder == str(first):
            started.set()
            try:
                await release.wait()
            except asyncio.CancelledError:
                await release.wait()  # A slow agent finishes after its replacement.
        return SessionSettings(AgentModel(project.folder), {})

    monkeypatch.setattr(acp_page, "test_connection", discover)
    monkeypatch.setattr(acp_page, "agent_command", lambda _: [sys.executable])
    page = acp_page.ACPPage({})
    qtbot.addWidget(page)
    page._edit(None)
    editor = page.findChild(acp_page._ProjectDialog)
    editor.folder.setText(str(tmp_path / "missing"))
    assert not editor.test.isEnabled()
    editor.folder.setText(str(tmp_path))
    editor.folder.setText(str(first))
    qtbot.waitUntil(lambda: editor.task is not None)
    previous = editor.task
    await asyncio.wait_for(started.wait(), 1)
    editor.folder.setText(str(second))
    editor.agent.setCurrentIndex(editor.agent.findData("codex"))
    qtbot.waitUntil(lambda: editor.task is not None)
    await editor.task
    release.set()
    await previous
    assert calls == [("roomkit-code", str(first)), ("codex", str(second))]
    assert str(second) in editor.feedback.text()
    editor.test.click()
    await editor.task
    assert calls[-1] == ("codex", str(second)) and len(calls) == 3
    editor.folder.setText(str(first))
    editor.reject()
    qtbot.wait(450)
    assert len(calls) == 3


async def test_opening_a_project_preserves_an_unavailable_saved_model(
    qtbot, tmp_path, monkeypatch
):
    from unittest.mock import AsyncMock

    from roomkit_assistant.acp_model import SessionSettings
    from roomkit_assistant.widgets.settings import acp_page

    project = ACPProject("codex", "Saved", str(tmp_path), model="retired")
    monkeypatch.setattr(acp_page, "agent_command", lambda _: [sys.executable])
    monkeypatch.setattr(
        acp_page, "test_connection", AsyncMock(return_value=SessionSettings(None, {}, ("model",)))
    )
    page = acp_page.ACPPage({})
    qtbot.addWidget(page)
    editor = acp_page._ProjectDialog(project, page)
    qtbot.addWidget(editor)
    editor.show()
    qtbot.waitUntil(lambda: editor.task is not None)
    await editor.task
    assert editor.selectors["model"].currentText() == "retired (unavailable)"
    assert editor.project() == project


def test_roomkit_code_mode_is_selected_per_project_without_a_connection(
    qtbot, tmp_path, monkeypatch
):
    from dataclasses import replace

    from roomkit_assistant.acp_projects import acp_projects
    from roomkit_assistant.widgets.settings.acp_page import ACPPage, _ProjectDialog

    monkeypatch.setattr(
        "roomkit_assistant.acp_projects.agent_command", lambda _: ["code", "--acp"]
    )
    project = ACPProject("roomkit-code", "Dev", str(tmp_path))
    page = ACPPage(
        {
            "acp_projects": json.dumps(
                [{"agent": project.agent, "name": project.name, "folder": project.folder}]
            )
        }
    )
    qtbot.addWidget(page)
    original_id = page.projects[0].channel_id
    assert page.projects == [project]
    assert project.command() == ["code", "--acp"]
    page._edit(0)
    dialog = page.findChild(_ProjectDialog)
    picker = dialog.selectors["mode"]
    assert picker.isVisible()
    assert [picker.itemData(i) for i in range(picker.count())] == ["", "ask", "plan", "yolo"]
    picker.setCurrentIndex(picker.findData("yolo"))
    picker.activated.emit(picker.currentIndex())
    dialog.save_button.click()
    (saved,) = acp_projects(page.get_settings())
    assert saved.command() == ["code", "--acp", "--mode", "yolo"]
    assert saved.channel_id != original_id
    with pytest.raises(ValueError, match="Unknown RoomKit Code mode"):
        replace(saved, mode="obsolete").command()


async def test_legacy_session_mode_is_applied_before_prompt_and_retired_modes_fail_closed(
    tmp_path,
):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    from roomkit_assistant.acp_agents import _ProjectConnection

    modes = SimpleNamespace(
        current_mode_id="ask",
        available_modes=[
            SimpleNamespace(id="ask", name="Ask"),
            SimpleNamespace(id="plan", name="Plan"),
        ],
    )
    opened = SimpleNamespace(session_id="new", config_options=[], modes=modes)
    peer = AsyncMock()
    peer.new_session.return_value = opened
    worker = _ProjectConnection(
        peer, ACPProject("codex", "Dev", str(tmp_path), mode="plan"), Mock()
    )
    assert await worker.new_session(cwd=str(tmp_path)) is opened
    peer.set_session_mode.assert_awaited_once_with(session_id="new", mode_id="plan")
    peer.set_config_option.assert_not_awaited()
    modes.available_modes.pop()
    modes.current_mode_id = "ask"
    with pytest.raises(ValueError, match="selected mode"):
        await worker.new_session(cwd=str(tmp_path))
    peer.prompt.assert_not_awaited()
