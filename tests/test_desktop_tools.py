"""The desktop tools (roomkit-tools) the assistant and dictation use.

No test here acts on the desktop: a call goes to a stand-in adapter, and the
real ones are only asked what this desktop serves, which runs no program.
"""

import asyncio

import pytest
import roomkit_tools
from roomkit.providers.ai import AIImagePart, AITextPart

from roomkit_assistant import desktop_tools
from roomkit_assistant.desktop_tools import DESKTOP_TOOL_NAMES
from roomkit_assistant.engine import Engine
from roomkit_assistant.stt_engine import STTEngine
from roomkit_assistant.toolset import SESSION_TOOLS, ToolSet


@pytest.fixture
def engine(qapp):
    eng = Engine()
    yield eng
    if eng._cleanup_monitor_task is not None:
        eng._cleanup_monitor_task.cancel()


class _Capture:
    definition = {"name": "screen_capture", "description": "Look.", "parameters": {}}

    async def handler(self, name, arguments):
        return [
            AITextPart(text="Captured the frontmost window of Notes."),
            AIImagePart(url="data:image/png;base64,iVBOR", mime_type="image/png"),
        ]


def test_every_desktop_tool_is_named():
    """A tool roomkit-tools adds or renames must be named here too: the names
    keep the desktop out of background tasks and give GPT-Live its words."""
    kinds = {tool.definition()["name"] for _, tool in desktop_tools._kinds()}

    assert kinds == set(DESKTOP_TOOL_NAMES)


def test_only_the_tools_this_desktop_serves_are_declared():
    for declared in desktop_tools.desktop_tools():
        assert declared["type"] == "function"
        assert declared["name"] in DESKTOP_TOOL_NAMES
        assert declared["parameters"]["type"] == "object"


def test_a_tool_the_desktop_does_not_serve_is_not_served(monkeypatch):
    monkeypatch.setattr(desktop_tools, "_adapters", lambda: {"screen_capture": _Capture()})

    assert desktop_tools.serves("screen_capture")
    assert not desktop_tools.serves("clipboard_paste")
    assert [t["name"] for t in desktop_tools.desktop_tools()] == ["screen_capture"]


async def test_a_capture_reaches_the_model_with_its_image(engine, monkeypatch):
    monkeypatch.setattr(desktop_tools, "_adapters", lambda: {"screen_capture": _Capture()})
    shown = []
    engine.tool_finished.connect(shown.append)

    text, image = await engine._handle_tool_call("screen_capture", {})

    assert isinstance(image, AIImagePart)
    assert shown[0].status == "completed"
    assert shown[0].text == text.text
    assert engine._pending_tool_calls == 0


class _Photo:
    definition = {"name": "camera_capture", "description": "Take a photo.", "parameters": {}}

    def __init__(self, url: str) -> None:
        self.url = url

    async def handler(self, name, arguments):
        return [
            AITextPart(text='{"camera": "MacBook Pro"}'),
            AIImagePart(url=self.url, mime_type="image/jpeg"),
        ]


async def test_a_photo_is_shown_in_the_chat_and_reaches_the_model(engine, monkeypatch):
    url = "data:image/jpeg;base64,/9j/4AAQ"
    monkeypatch.setattr(desktop_tools, "_adapters", lambda: {"camera_capture": _Photo(url)})
    shown: list[tuple] = []
    engine.images_shown.connect(shown.append)

    text, image = await engine._handle_tool_call("camera_capture", {})

    assert image.url == url
    ((photo,),) = shown
    assert photo.data_url == url


async def test_a_photo_the_chat_cannot_hold_still_reaches_the_model(engine, monkeypatch):
    url = "data:image/gif;base64,R0lGOD"
    monkeypatch.setattr(desktop_tools, "_adapters", lambda: {"camera_capture": _Photo(url)})
    shown: list[tuple] = []
    engine.images_shown.connect(shown.append)

    text, image = await engine._handle_tool_call("camera_capture", {})

    assert image.url == url
    assert shown == []


async def test_a_screen_capture_is_not_shown_in_the_chat(engine, monkeypatch):
    monkeypatch.setattr(desktop_tools, "_adapters", lambda: {"screen_capture": _Capture()})
    shown: list[tuple] = []
    engine.images_shown.connect(shown.append)

    await engine._handle_tool_call("screen_capture", {})

    assert shown == []


async def test_a_background_task_gets_no_desktop_tool():
    tools = ToolSet(builtin=[{"name": name} for name in DESKTOP_TOOL_NAMES], cli=[], mcp=[])
    task_room = type("Room", (), {"metadata": {"task_id": "t1"}})()
    context = type("Context", (), {"room": task_room})()

    config = await tools.turn_config()(None, context)

    assert set(DESKTOP_TOOL_NAMES) <= SESSION_TOOLS
    assert config.tools == []


async def test_a_dictation_paste_that_fails_says_why(qapp, monkeypatch):
    async def refused(text):
        raise roomkit_tools.AccessRefusedError(
            "Access refused: allow Accessibility. The text is on the clipboard."
        )

    monkeypatch.setattr(desktop_tools, "paste", refused)
    stt = STTEngine()
    errors = []
    stt.error_occurred.connect(errors.append)

    stt.paste_text("Bonjour")
    for _ in range(100):
        if errors:
            break
        await asyncio.sleep(0.01)

    assert errors == ["Access refused: allow Accessibility. The text is on the clipboard."]
