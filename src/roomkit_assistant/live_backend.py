"""GPT-Live and its backend: what each is told of the other.

The live model holds no tools: it hands the work to a backend OpenAI hosts,
and knows of it only what its instructions say.  Told nothing, it answers "I
am hanging up" and never hands the request over.  roomkit writes that part of
the instructions (``LiveDelegationPolicy``); this module gives it the app's
tools, grouped: one line per tool gets fewer requests handed over, and with
Tool Search the session does not declare the MCP tools at all.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from roomkit.providers.openai import LiveDelegationPolicy

    from roomkit_assistant.toolset import ToolSet

# The backend's prompt.  Adapted from roomkit's
# examples/realtime_voice_local_openai_live.py, minus its demo tools: the
# backend answers through the live model, which speaks the result in its own
# words, the goodbye included.
BACKEND_INSTRUCTIONS = (
    "You are helping an assistant during a live voice conversation. The request may "
    "contain transcription errors; use the most likely intent. Use the available tools "
    "when they help. When the user says goodbye or that's all, asks to hang up or will call "
    "back later, call end_conversation at once, without asking for confirmation: the "
    'assistant says goodbye itself. Thanks, "ok" or "that\'s good" followed by another '
    "request is that request: do it, and keep the call open. Never call end_conversation for "
    "any other reason. Answer in the language the user speaks. "
    "Return the verified result in concise, conversational plain text — no Markdown, no raw "
    "JSON — and never claim an action completed without a tool result confirming it."
)

# What the built-ins do, for a model that cannot call them: a line is there
# when the session has one of its tools.
_BUILTIN_LINES: tuple[tuple[frozenset[str], str], ...] = (
    (
        frozenset({"end_conversation"}),
        "Call: end it. Nothing else ends it, not even a goodbye.",
    ),
    (
        frozenset({"get_current_date", "get_current_time", "get_roomkit_info"}),
        "Date, time and information about roomkit.",
    ),
    (
        frozenset({"list_attitudes", "set_attitude"}),
        "Your attitude: list the presets, switch to one.",
    ),
    (
        frozenset({"get_desktop_context"}),
        "The shared foreground app, site and recent typing activity, without taking a screenshot.",
    ),
    (
        frozenset({"screen_capture", "active_window", "selected_text"}),
        "The screen: look at it, name the window in front, read the selected text.",
    ),
    (
        frozenset({"camera_list", "camera_capture"}),
        "The camera: list the cameras; take a photo when the user asks for one, then"
        " say what you see in it.",
    ),
    (
        frozenset({"clipboard_read", "clipboard_write", "clipboard_paste"}),
        "Clipboard: read it, copy text, paste text into the field the user is typing in.",
    ),
    (
        frozenset({"audio_volume", "media_control"}),
        "Sound: the volume and mute, play or pause, next, previous.",
    ),
    (
        frozenset({"timer_start", "timer_list", "timer_cancel"}),
        "Timers: start one, list them, cancel one.",
    ),
    (
        frozenset({"app_list", "app_open"}),
        "Applications: list them, open one or a web page.",
    ),
    (
        frozenset({"recall_conversations"}),
        "Memory: find what was said in earlier conversations.",
    ),
    (
        frozenset({"generate_image"}),
        "Images: draw one, or change one.",
    ),
    (
        frozenset({"list", "read", "pdf_read"}),
        "Files in the folders you were given: list one, read a text file or a PDF.",
    ),
    (
        frozenset({"move", "copy", "make_directory", "trash"}),
        "Files: move, copy, make a folder, put in the Trash; only what the user asked or "
        "agreed to.",
    ),
    (
        frozenset({"web_search", "web_fetch"}),
        "The web: search it, read a page.",
    ),
)

# "Is done" hung up on "c'est bon, on va redescendre" (that's good, let's bring
# it down) about 1 time in 5: thanks or "that's good" often opens a request.
_HANG_UP_WHEN = (
    "The user says goodbye or that's all, asks to hang up or will call back later. Thanks or "
    '"that\'s good" followed by another request is that request, not a goodbye.'
)

# The names of one server's tools, in characters: enough for about a hundred,
# so a huge server does not fill the live model's instructions.
_SERVER_LINE_MAX = 2000
_CLI_LINE_MAX = 160


def delegation_policy(backend_tools: Sequence[str]) -> LiveDelegationPolicy:
    """The live model's delegation section, over *backend_tools*.

    roomkit reads the lines when the session opens: the provider is built
    before the tools are known, so the caller fills them in between.
    """
    from roomkit.providers.openai import LiveDelegationPolicy

    return LiveDelegationPolicy(backend_tools=backend_tools, delegate_when=[_HANG_UP_WHEN])


def describe_tools(tools: ToolSet) -> list[str]:
    """What the backend can do with *tools*: the built-ins by what they serve,
    a line per CLI tool, a line per MCP server."""
    names = {t["name"] for t in tools.builtin}
    lines = [line for served, line in _BUILTIN_LINES if served & names]
    described = frozenset().union(*(served for served, _ in _BUILTIN_LINES))
    others = [t for t in tools.builtin if t["name"] not in described]
    lines += [_tool_line(t) for t in (*others, *tools.cli)]

    servers: dict[str, list[str]] = {}
    for tool in tools.mcp:
        server = " ".join(tools.servers.get(tool["name"], "").split())
        servers.setdefault(server or "Other tools", []).append(tool["name"].replace("_", " "))
    return lines + [_server_line(server, served) for server, served in servers.items()]


def _tool_line(tool: dict[str, Any]) -> str:
    first = str(tool.get("description") or "").strip().partition("\n")[0].strip()
    return f"{tool['name']}: {first[:_CLI_LINE_MAX]}" if first else str(tool["name"])


def _server_line(server: str, names: list[str]) -> str:
    kept: list[str] = []
    size = 0
    for name in names:
        size += len(name) + 2
        if kept and size > _SERVER_LINE_MAX:
            return f"{server}: {', '.join(kept)}, and {len(names) - len(kept)} more."
        kept.append(name)
    return f"{server}: {', '.join(kept)}."
