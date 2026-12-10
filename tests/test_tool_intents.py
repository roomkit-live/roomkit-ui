"""The sentence a model writes with each tool call (roomkit's
``tool_call_intents``) becomes the title of its row in the chat."""

from __future__ import annotations

import json
from typing import Any

import pytest
from PySide6.QtWidgets import QLabel

from roomkit_assistant.engine import Engine
from roomkit_assistant.tool_events import ToolCall, ToolResult
from roomkit_assistant.widgets.tool_activity import ToolActivity


@pytest.fixture
def engine(qapp):
    eng = Engine()
    yield eng
    if eng._cleanup_monitor_task is not None:
        eng._cleanup_monitor_task.cancel()


async def test_the_model_s_sentence_reaches_the_row_of_its_call(engine):
    """End to end through roomkit: the channel shows the model the intent
    property, takes it out of the arguments, and the handler's row gets it."""
    from roomkit import ChannelCategory, RoomKit, SMSChannel, TextContent
    from roomkit.channels import AIChannel
    from roomkit.models import InboundMessage
    from roomkit.providers.ai import AIResponse, AIToolCall, MockAIProvider
    from roomkit.providers.sms import MockSMSProvider

    from roomkit_assistant.toolset import ToolSet

    sentence = "Je regarde la date du jour"
    script = [
        AIResponse(
            content="",
            finish_reason="tool_calls",
            tool_calls=[
                AIToolCall(
                    id="tc-date",
                    name="get_current_date",
                    arguments={"_roomkit_intent": sentence},
                )
            ],
        ),
        AIResponse(content="done", finish_reason="stop"),
    ]
    provider = MockAIProvider(ai_responses=script)
    received: list[dict[str, Any]] = []
    rows: list[ToolCall] = []
    engine.tool_started.connect(rows.append)
    handle = engine._handle_tool_call

    async def handler(name: str, arguments: dict) -> Any:
        received.append(dict(arguments))
        return await handle(name, arguments)

    toolset = ToolSet(
        builtin=[
            {
                "name": "get_current_date",
                "description": "Today's date.",
                "parameters": {"type": "object", "properties": {}},
            }
        ],
        cli=[],
        mcp=[],
    )
    from roomkit_assistant.hooks import register_tool_intents

    kit = RoomKit()
    register_tool_intents(kit, engine._tool_intents)
    kit.register_channel(
        AIChannel(
            "ai",
            provider=provider,
            tool_handler=handler,
            config_provider=toolset.turn_config(),
            tool_call_intents=True,
            **toolset.channel_options(),
        )
    )
    kit.register_channel(SMSChannel("sms", provider=MockSMSProvider()))
    await kit.create_room(room_id="r1")
    await kit.attach_channel("r1", "ai", category=ChannelCategory.INTELLIGENCE)
    await kit.attach_channel("r1", "sms")
    await kit.process_inbound(
        InboundMessage(channel_id="sms", sender_id="u", content=TextContent(body="date?"))
    )
    await kit.close()

    assert received == [{}]  # the tool never sees the sentence
    assert [row.intent for row in rows] == [sentence]
    assert engine._tool_intents == {}


async def test_a_call_without_a_sentence_keeps_its_tool_name(engine):
    rows: list[ToolCall] = []
    engine.tool_started.connect(rows.append)
    await engine._handle_tool_call("get_current_date", {})
    assert rows[0].intent == ""


async def test_the_hook_notes_each_sentence_by_call_and_allows_the_call():
    from roomkit import HookResult

    from roomkit_assistant.hooks import register_tool_intents

    hooks: dict[str, Any] = {}

    class Kit:
        def hook(self, trigger, execution, name=""):
            def register(function):
                hooks[name] = function
                return function

            return register

    intents: dict[str, str] = {}
    register_tool_intents(Kit(), intents)

    class Event:
        tool_call_id = "c1"
        intent = "Je cherche la fiche du modem"

    result = await hooks["tool_intent"](Event(), None)
    assert intents == {"c1": "Je cherche la fiche du modem"}
    assert result == HookResult.allow()

    Event.intent = None
    Event.tool_call_id = "c2"
    await hooks["tool_intent"](Event(), None)
    assert "c2" not in intents

    for index in range(100):
        Event.intent = "x"
        Event.tool_call_id = f"many-{index}"
        await hooks["tool_intent"](Event(), None)
    assert len(intents) == 64


def test_the_row_shows_the_sentence_and_the_tool_beside_its_status(qapp):
    call = ToolCall(
        id="1",
        name="web_search",
        arguments_json=json.dumps({"query": "Bell 3000"}),
        intent="Je cherche la fiche du modem Bell 3000",
    )
    row = ToolActivity(call)
    labels = [label.text() for label in row.findChildren(QLabel) if label.text()]
    assert "Je cherche la fiche du modem Bell 3000" in row._title._full_text
    assert any(text.startswith("Web search · ") for text in labels), labels
    row.finish(ToolResult("1", "completed", "{}"))
    assert "Web search · Done" in [label.text() for label in row.findChildren(QLabel)]

    plain = ToolActivity(ToolCall(id="2", name="web_search", arguments_json="{}"))
    assert plain._title._full_text == "Web search"


def test_history_keeps_the_sentence_and_reads_rows_saved_without_one(qapp):
    call = ToolCall(id="1", name="read", arguments_json="{}", intent="Je lis le fichier")
    snapshot = ToolActivity(call).snapshot()
    assert ToolCall(**snapshot["call"]) == call
    plain = ToolActivity(ToolCall(id="2", name="read", arguments_json="{}")).snapshot()
    assert "intent" not in plain["call"]  # saved as before
    assert ToolCall(**plain["call"]).intent == ""
