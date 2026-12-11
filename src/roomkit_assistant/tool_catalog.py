"""The app's own tools as Settings → Integrations → Tools lists them, and which
the user turned off.

Every tool the app serves itself (the built-ins, the desktop, files and web
tools of roomkit-tools, memory, drawing) has an entry here, by the name the
model reads.  All are on by default: the setting keeps the names turned off
(``disabled_tools``, a JSON array), so a tool a release adds starts on.  A
tool turned off is not declared to the model, and the engine refuses a call
to it.  MCP servers and CLI tools keep their own switches on their tabs.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

SETTING = "disabled_tools"


@dataclass(frozen=True)
class ToolEntry:
    name: str
    group: str
    label: str
    description: str


# In the order the tab shows them.
CATALOG: tuple[ToolEntry, ...] = (
    ToolEntry("get_current_date", "Information", "Date", "Today's date."),
    ToolEntry("get_current_time", "Information", "Time", "The time now."),
    ToolEntry("get_roomkit_info", "Information", "About roomkit", "What roomkit is."),
    ToolEntry("end_conversation", "Conversation", "Hang up", "End the conversation."),
    ToolEntry("list_attitudes", "Conversation", "List attitudes", "The attitude presets."),
    ToolEntry("set_attitude", "Conversation", "Change attitude", "Switch to another manner."),
    ToolEntry(
        "name_speaker",
        "Conversation",
        "Name voices",
        "Give a voice the name it introduces itself with (speaker identification).",
    ),
    ToolEntry(
        "recall_conversations",
        "Memory",
        "Earlier conversations",
        "Find what was said in earlier conversations (memory on).",
    ),
    ToolEntry(
        "generate_image",
        "Images",
        "Draw",
        "Draw an image or change one (Images tab).",
    ),
    ToolEntry(
        "get_desktop_context",
        "Desktop",
        "Read context in Realtime",
        "Only when sharing is enabled below. Read the shared app, site and recent activity.",
    ),
    ToolEntry("screen_capture", "Desktop", "Screen", "Look at the screen."),
    ToolEntry("camera_list", "Desktop", "Cameras", "The cameras a photo can be taken with."),
    ToolEntry("camera_capture", "Desktop", "Photo", "Take a photo with the camera."),
    ToolEntry("active_window", "Desktop", "Window in front", "Name the window in front."),
    ToolEntry("selected_text", "Desktop", "Selection", "Read the selected text."),
    ToolEntry("clipboard_read", "Desktop", "Read the clipboard", "What was copied."),
    ToolEntry("clipboard_write", "Desktop", "Copy", "Put text on the clipboard."),
    ToolEntry("clipboard_paste", "Desktop", "Paste", "Paste text where you type."),
    ToolEntry("audio_volume", "Desktop", "Volume", "Set the volume, mute."),
    ToolEntry("media_control", "Desktop", "Media keys", "Play, pause, next, previous."),
    ToolEntry("timer_start", "Desktop", "Start a timer", "Ring after a while."),
    ToolEntry("timer_list", "Desktop", "List timers", "The timers running."),
    ToolEntry("timer_cancel", "Desktop", "Cancel a timer", "Stop a timer."),
    ToolEntry("app_list", "Desktop", "List applications", "The installed applications."),
    ToolEntry("app_open", "Desktop", "Open", "Open an application or a web page."),
    ToolEntry("list", "Files", "List folders", "What a folder holds."),
    ToolEntry("read", "Files", "Read files", "A text file's lines."),
    ToolEntry("pdf_read", "Files", "Read PDFs", "A PDF's text, page by page."),
    ToolEntry("move", "Files", "Move", "Move or rename a file or a folder, never overwriting."),
    ToolEntry("copy", "Files", "Copy", "Copy a file or a folder, never overwriting."),
    ToolEntry("make_directory", "Files", "New folder", "Make a folder."),
    ToolEntry("trash", "Files", "Move to the Trash", "Nothing is deleted for good."),
    ToolEntry("web_search", "Web", "Search the web", "Look something up on the web."),
    ToolEntry("web_fetch", "Web", "Read web pages", "A page's text, from its address."),
)

GROUPS: tuple[str, ...] = tuple(dict.fromkeys(entry.group for entry in CATALOG))


_GROUP_OF = {entry.name: entry.group for entry in CATALOG}


def group_of(name: str) -> str:
    """The group *name* is listed under, "" for a tool not the app's own."""
    return _GROUP_OF.get(name, "")


def disabled_tools(settings: dict[str, Any]) -> frozenset[str]:
    """The names the user turned off; a value that does not parse turns nothing off."""
    raw = settings.get(SETTING, "[]")
    try:
        names = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return frozenset()
    if not isinstance(names, list):
        return frozenset()
    return frozenset(name for name in names if isinstance(name, str))


def stored(disabled: set[str] | frozenset[str]) -> str:
    """The setting's value for *disabled*, in the catalogue's order (stable
    for the same choice), names the catalogue does not know kept after."""
    known = [entry.name for entry in CATALOG if entry.name in disabled]
    return json.dumps(known + sorted(set(disabled) - set(known)))


def offered(tools: list[dict[str, Any]], settings: dict[str, Any]) -> list[dict[str, Any]]:
    """*tools* without those the user turned off."""
    off = disabled_tools(settings)
    return [tool for tool in tools if tool.get("name") not in off]
