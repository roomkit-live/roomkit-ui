"""The desktop tools (roomkit-tools): what the assistant does beside the user on
this computer — look at the screen, take a photo with the camera, read and write
the clipboard, paste where the user types, name the window in front and read its
selection, set the volume and press the media keys, run timers, list and open
applications.

One ``LocalDesktop`` serves the app: the timers it runs ring after the session
that started them, while the app runs. roomkit-tools finds what this desktop
serves (a Wayland compositor without a window list, no display at all): a tool
it cannot serve is not declared, since a dead tool teaches the model to call
into a void. Its adapters raise ``ToolRefusedError`` (nothing ran) and
``ToolFailedError`` (it ran and failed) as the engine's other tools do.
"""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from roomkit_tools import LocalDesktop

# Every desktop tool, in the order the model reads them.
DESKTOP_TOOL_NAMES = (
    "screen_capture",
    "camera_list",
    "camera_capture",
    "active_window",
    "selected_text",
    "clipboard_read",
    "clipboard_write",
    "clipboard_paste",
    "audio_volume",
    "media_control",
    "timer_start",
    "timer_list",
    "timer_cancel",
    "app_list",
    "app_open",
)


@functools.cache
def desktop() -> LocalDesktop:
    """The app's one desktop: its timers live as long as the app."""
    from roomkit_tools import LocalDesktop

    return LocalDesktop()


def _kinds() -> tuple[tuple[Any, Any], ...]:
    """Each desktop tool's roomkit adapter and roomkit-tools type."""
    import roomkit_tools as rt

    return (
        (rt.ScreenCapture, rt.ScreenCaptureTool),
        (rt.CameraList, rt.CameraListTool),
        (rt.CameraCapture, rt.CameraCaptureTool),
        (rt.ActiveWindow, rt.ActiveWindowTool),
        (rt.SelectedText, rt.SelectedTextTool),
        (rt.ClipboardRead, rt.ClipboardReadTool),
        (rt.ClipboardWrite, rt.ClipboardWriteTool),
        (rt.ClipboardPaste, rt.ClipboardPasteTool),
        (rt.AudioVolume, rt.AudioVolumeTool),
        (rt.MediaControl, rt.MediaControlTool),
        (rt.TimerStart, rt.TimerStartTool),
        (rt.TimerList, rt.TimerListTool),
        (rt.TimerCancel, rt.TimerCancelTool),
        (rt.AppList, rt.AppListTool),
        (rt.AppOpen, rt.AppOpenTool),
    )


@functools.cache
def _adapters() -> dict[str, Any]:
    """The roomkit adapter of each tool this desktop serves, by name."""
    served: dict[str, Any] = {}
    for adapter, tool_type in _kinds():
        tool = tool_type(desktop())
        if tool.is_available():
            wrapped = adapter(tool)
            served[wrapped.definition["name"]] = wrapped
    return served


def desktop_tools() -> list[dict]:
    """The declarations of the tools this desktop serves, as the built-ins'."""
    return [{"type": "function", **adapter.definition} for adapter in _adapters().values()]


def serves(name: str) -> bool:
    """Whether *name* is a desktop tool this desktop serves."""
    return name in DESKTOP_TOOL_NAMES and name in _adapters()


async def call_desktop_tool(name: str, arguments: dict[str, Any]) -> str | list[Any]:
    """Run desktop tool *name*: its text, or its text and the image a screen
    capture or a photo took."""
    output: str | list[Any] = await _adapters()[name].handler(name, arguments)
    return output


async def paste(text: str) -> None:
    """Paste dictated *text* where the user types; a refusal or failure raises
    ``roomkit_tools.ToolError``, whose message says what to do (the text stays
    on the clipboard when only the keystroke failed)."""
    from roomkit_tools import ClipboardPasteTool

    await ClipboardPasteTool(desktop()).call({"text": text})
