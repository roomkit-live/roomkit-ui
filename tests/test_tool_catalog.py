"""The app's own tools as Integrations → Tools lists them, and which are off."""

import json

from roomkit_assistant import tool_catalog
from roomkit_assistant.builtin_tools import BUILTIN_TOOLS
from roomkit_assistant.desktop_context import TOOL as DESKTOP_CONTEXT_TOOL
from roomkit_assistant.desktop_tools import DESKTOP_TOOL_NAMES
from roomkit_assistant.file_tools import FILE_TOOL_NAMES
from roomkit_assistant.image_generation import GENERATE_IMAGE_TOOL
from roomkit_assistant.memory import RECALL_TOOL
from roomkit_assistant.speaker_naming import NAME_SPEAKER_TOOL
from roomkit_assistant.web_tools import WEB_TOOL_NAMES


def test_every_tool_the_app_serves_has_its_switch():
    """A tool added without an entry could never be turned off."""
    served = {
        t["name"] for t in (*BUILTIN_TOOLS, RECALL_TOOL, GENERATE_IMAGE_TOOL, DESKTOP_CONTEXT_TOOL)
    }
    served |= {NAME_SPEAKER_TOOL["name"], *DESKTOP_TOOL_NAMES, *FILE_TOOL_NAMES, *WEB_TOOL_NAMES}

    names = [entry.name for entry in tool_catalog.CATALOG]
    assert len(names) == len(set(names))
    assert set(names) == served


def test_everything_is_on_until_turned_off():
    assert tool_catalog.disabled_tools({}) == frozenset()
    assert tool_catalog.disabled_tools({"disabled_tools": "[]"}) == frozenset()

    off = tool_catalog.disabled_tools({"disabled_tools": '["web_search", "read"]'})

    assert off == {"web_search", "read"}


def test_a_value_that_does_not_parse_turns_nothing_off():
    for raw in ("not json", '{"web_search": true}', "[1, null]"):
        assert tool_catalog.disabled_tools({"disabled_tools": raw}) == frozenset()


def test_the_stored_value_follows_the_catalogue_and_keeps_unknown_names():
    stored = tool_catalog.stored({"web_fetch", "a_later_tool", "get_current_date"})

    assert json.loads(stored) == ["get_current_date", "web_fetch", "a_later_tool"]


def test_offered_leaves_out_what_is_off():
    tools = [{"name": "read"}, {"name": "web_search"}, {"name": "app_open"}]

    offered = tool_catalog.offered(tools, {"disabled_tools": '["web_search"]'})

    assert [t["name"] for t in offered] == ["read", "app_open"]
