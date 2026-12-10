"""A failed tool call must raise: since roomkit 0.95, Gemini (text and Live)
reads any returned body as a success, whatever its keys say."""

import asyncio
import json

import pytest
from roomkit import ToolFailedError, ToolRefusedError

from roomkit_assistant import desktop_tools
from roomkit_assistant.engine import Engine


@pytest.fixture
def engine(qapp):
    eng = Engine()
    yield eng
    if eng._cleanup_monitor_task is not None:
        eng._cleanup_monitor_task.cancel()


class _FailingAppMCP:
    """An MCP manager whose one tool is an MCP App tool that fails."""

    def get_app_tool_info(self, name):
        return {"uri": "ui://srv/main", "server": "srv"}

    async def handle_tool_call(self, name, arguments):
        raise ToolFailedError("Tool call timed out after 60s")


async def test_a_failed_mcp_app_tool_raises_and_still_reaches_its_widget(engine):
    engine._mcp = _FailingAppMCP()
    shown = []
    calls = []
    engine.tool_started.connect(calls.append)
    engine.tool_finished.connect(shown.append)

    with pytest.raises(ToolFailedError, match="timed out"):
        await engine._handle_tool_call("chart", {})

    assert len(shown) == len(calls) == 1
    assert shown[0].call_id == calls[0].id
    assert shown[0].status == "failed"
    assert json.loads(shown[0].text) == {"error": "Tool call timed out after 60s"}
    assert calls[0].resource_uri == "ui://srv/main"
    assert engine._pending_tool_calls == 0


async def test_ordinary_tools_report_the_actual_result(engine):
    calls, results = [], []
    engine.tool_started.connect(calls.append)
    engine.tool_finished.connect(results.append)
    text = await engine._handle_tool_call("get_current_date", {})
    assert len(calls) == len(results) == 1
    assert results[0].call_id == calls[0].id
    assert results[0].status == "completed"
    assert results[0].text == text
    assert "date" in json.loads(text)


async def test_same_tool_can_finish_out_of_order(engine, monkeypatch):
    calls, results = [], []
    engine.tool_started.connect(calls.append)
    engine.tool_finished.connect(results.append)
    release = asyncio.Event()

    async def dispatch(_name, arguments):
        if arguments["number"] == 1:
            await release.wait()
        return json.dumps(arguments)

    monkeypatch.setattr(engine, "_dispatch_tool_call", dispatch)
    first = asyncio.create_task(engine._handle_tool_call("search", {"number": 1}))
    await asyncio.sleep(0)
    await engine._handle_tool_call("search", {"number": 2})
    release.set()
    await first
    assert calls[0].id != calls[1].id
    assert [r.call_id for r in results] == [calls[1].id, calls[0].id]
    assert [json.loads(r.text)["number"] for r in results] == [2, 1]


async def test_cancelled_tool_reports_stopped_and_still_propagates_cancellation(engine):
    class WaitingMCP:
        def get_app_tool_info(self, _name):
            return None

        async def handle_tool_call(self, _name, _arguments):
            await asyncio.Event().wait()

    engine._mcp = WaitingMCP()
    results = []
    engine.tool_finished.connect(results.append)
    task = asyncio.create_task(engine._handle_tool_call("search", {}))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(results) == 1
    assert results[0].status == "cancelled"
    assert engine._pending_tool_calls == 0


async def test_unknown_tool_is_never_shown_as_successful(engine):
    results = []
    engine.tool_finished.connect(results.append)
    assert await engine._handle_tool_call("missing", {}) == '{"error": "Unknown tool"}'
    assert results[0].status == "failed"


class _RefusingPaste:
    """A desktop paste refused before anything ran, as roomkit-tools refuses one."""

    async def handler(self, name, arguments):
        raise ToolRefusedError("Invalid input: text must not be empty")


class _FailingPaste:
    """A desktop paste whose keystroke failed once the text was copied."""

    async def handler(self, name, arguments):
        raise ToolFailedError("Unsupported resource: install xdotool")


@pytest.mark.parametrize(
    ("adapter", "error"), [(_RefusingPaste, ToolRefusedError), (_FailingPaste, ToolFailedError)]
)
async def test_a_desktop_tool_that_fails_raises_and_shows_failed(
    engine, monkeypatch, adapter, error
):
    monkeypatch.setattr(desktop_tools, "_adapters", lambda: {"clipboard_paste": adapter()})
    shown = []
    engine.tool_finished.connect(shown.append)

    with pytest.raises(error):
        await engine._handle_tool_call("clipboard_paste", {"text": ""})

    assert shown[0].status == "failed"
    assert engine._pending_tool_calls == 0
