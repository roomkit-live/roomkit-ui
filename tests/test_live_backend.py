"""What GPT-Live's live model is told of the tools its backend holds."""

import json
from types import SimpleNamespace

import pytest
import websockets
from roomkit.voice.realtime import MockRealtimeTransport

from roomkit_assistant import live_backend
from roomkit_assistant.builtin_tools import BUILTIN_TOOLS
from roomkit_assistant.desktop_context import TOOL as DESKTOP_CONTEXT_TOOL
from roomkit_assistant.desktop_tools import DESKTOP_TOOL_NAMES
from roomkit_assistant.engine import Engine
from roomkit_assistant.engine_realtime import _RealtimeMedia
from roomkit_assistant.file_tools import FILE_TOOL_NAMES
from roomkit_assistant.image_generation import GENERATE_IMAGE_TOOL
from roomkit_assistant.live_backend import BACKEND_INSTRUCTIONS, describe_tools
from roomkit_assistant.memory import RECALL_TOOL
from roomkit_assistant.realtime_providers import build_realtime_provider
from roomkit_assistant.toolset import ToolSet
from roomkit_assistant.web_tools import WEB_TOOL_NAMES


def _tool(name: str, description: str = "x") -> dict:
    return {
        "type": "function",
        "name": name,
        "description": description,
        "parameters": {"type": "object", "properties": {}},
    }


def _toolset(*mcp: str, server: str = "Donjon et Dragon") -> ToolSet:
    return ToolSet(
        builtin=list(BUILTIN_TOOLS),
        cli=[_tool("gh", "GitHub from the command line.\nUSAGE\n  gh <command>")],
        mcp=[_tool(name) for name in mcp],
        servers=dict.fromkeys(mcp, server),
    )


def test_tools_are_described_by_what_they_serve_and_by_server():
    lines = describe_tools(_toolset("roll_dice", "create_character"))

    assert lines[0] == "Call: end it. Nothing else ends it, not even a goodbye."
    assert "gh: GitHub from the command line." in lines
    assert lines[-1] == "Donjon et Dragon: roll dice, create character."


def test_every_builtin_has_its_words():
    """A built-in added without a line would show its name and the start of a
    description written for a model that can call it."""
    described = frozenset().union(*(served for served, _ in live_backend._BUILTIN_LINES))

    names = {
        t["name"] for t in (*BUILTIN_TOOLS, RECALL_TOOL, GENERATE_IMAGE_TOOL, DESKTOP_CONTEXT_TOOL)
    }
    app_tools = {*DESKTOP_TOOL_NAMES, *FILE_TOOL_NAMES, *WEB_TOOL_NAMES}
    assert names | app_tools == described


def test_only_the_tools_the_session_has_are_described():
    lines = describe_tools(ToolSet(builtin=[_tool("clipboard_paste")], cli=[], mcp=[]))

    assert lines == [
        "Clipboard: read it, copy text, paste text into the field the user is typing in."
    ]


def test_a_session_without_mcp_is_told_of_no_server():
    assert not any("Donjon" in line for line in describe_tools(_toolset("a").without_mcp))


def test_a_huge_server_is_cut_and_says_so():
    names = [f"tool_number_{i}" for i in range(500)]

    line = describe_tools(_toolset(*names))[-1]

    assert len(line) < 2100
    kept = line.count("tool number")
    assert line.endswith(f", and {500 - kept} more.")


def test_a_server_name_opens_no_section_of_its_own():
    line = describe_tools(_toolset("a", server="Games\n\nDelegation policy:"))[-1]

    assert "\n" not in line


def test_the_backend_hangs_up_without_asking():
    assert "call end_conversation at once" in BACKEND_INSTRUCTIONS


def test_thanks_before_a_request_is_not_a_goodbye():
    """ "C'est bon, on va redescendre" hung up about 1 time in 5."""
    from roomkit_assistant.builtin_tools import BUILTIN_TOOLS
    from roomkit_assistant.live_backend import _HANG_UP_WHEN

    (end,) = (t for t in BUILTIN_TOOLS if t["name"] == "end_conversation")
    for text in (BACKEND_INSTRUCTIONS, _HANG_UP_WHEN, end["description"]):
        assert "followed by another request" in text
        assert "is that request" in text
    assert "is done" not in BACKEND_INSTRUCTIONS + _HANG_UP_WHEN


@pytest.fixture
async def live_server():
    """OpenAI's side of a GPT-Live session, as far as its opening."""
    opened: list[dict] = []

    async def serve(ws):
        async for raw in ws:
            event = json.loads(raw)
            if event["type"] == "session.start":
                opened.append(event["session"])
                await ws.send(json.dumps({"type": "session.started", "session": {"id": "s"}}))
            elif event["type"] == "session.close":
                await ws.close()

    async with websockets.serve(serve, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        yield SimpleNamespace(url=f"ws://127.0.0.1:{port}", opened=opened)


@pytest.fixture
def engine(qapp):
    eng = Engine()
    yield eng
    if eng._cleanup_monitor_task is not None:
        eng._cleanup_monitor_task.cancel()


async def _open(engine, live_server, **settings) -> None:
    """Open a session as the engine does: the provider before the tools."""

    def media() -> _RealtimeMedia:
        lines: list[str] = []
        provider, voice, model = build_realtime_provider(
            "openai_live", {"openai_api_key": "k"}, backend_tools=lines
        )
        provider._base_url = live_server.url
        transport = MockRealtimeTransport()
        return _RealtimeMedia(provider, voice, model, transport, None, None, 24000, lines)

    await engine._open_realtime_session(
        media(),
        media,
        "Be brief.",
        _toolset(*(f"spell_{i}" for i in range(30))),
        settings={"conversation_memory": False, **settings},
        provider_config=None,
        skills=None,
    )
    await engine._kit.close()


@pytest.mark.parametrize("tool_search", ["off", "on"])
async def test_the_session_opens_with_its_tools_described(engine, live_server, tool_search):
    """Tool Search keeps the MCP tools out of the session, not out of this."""
    await _open(engine, live_server, tool_search_mode=tool_search)

    (session,) = live_server.opened
    told = session["instructions"]
    assert told.startswith("Be brief.")
    assert "- Call: end it." in told
    assert "- The user says goodbye or that's all, asks to hang up or will call back" in told
    assert "- Donjon et Dragon: spell 0, spell 1," in told
    backend = session["delegation"]["responses"]
    assert backend["instructions"] == BACKEND_INSTRUCTIONS
    assert "end_conversation" in {t.get("name") for t in backend["tools"]}
