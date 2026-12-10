"""The app tools a session declares: on unless turned off, refused when off."""

import json
from pathlib import Path

import pytest

from roomkit_assistant.engine import Engine


@pytest.fixture
def engine(qapp):
    eng = Engine()
    yield eng
    if eng._cleanup_monitor_task is not None:
        eng._cleanup_monitor_task.cancel()


def _names(toolset) -> set[str]:
    return {t["name"] for t in toolset.builtin}


async def test_the_file_and_web_tools_are_declared_on_the_chosen_folders(engine, tmp_path):
    folder = tmp_path / "files"
    folder.mkdir()
    (folder / "a.txt").write_text("from a file\n")

    toolset = await engine._setup_tools({"file_tool_folders": json.dumps([str(folder)])})

    assert {"list", "read", "pdf_read", "web_search", "web_fetch"} <= _names(toolset)
    read = await engine._dispatch_tool_call("read", {"path": str(folder.resolve() / "a.txt")})
    assert "from a file" in read


async def test_a_tool_turned_off_is_neither_declared_nor_run(engine):
    settings = {
        "disabled_tools": json.dumps(["get_current_date", "web_fetch", "end_conversation"])
    }

    toolset = await engine._setup_tools(settings)

    assert not {"get_current_date", "web_fetch", "end_conversation"} & _names(toolset)
    assert {"get_current_time", "web_search"} <= _names(toolset)
    refused = await engine._dispatch_tool_call("get_current_date", {})
    assert json.loads(refused) == {"error": "Unknown tool"}


async def test_without_a_reachable_folder_no_file_tool_is_declared(engine):
    toolset = await engine._setup_tools({})

    assert not {"list", "read", "pdf_read"} & _names(toolset)
    assert engine._files is None


async def test_a_search_that_cannot_run_says_why_in_the_chat(engine):
    notices: list[str] = []
    engine.session_notice.connect(notices.append)

    toolset = await engine._setup_tools({"web_search_provider": "openai"})

    assert "web_search" not in _names(toolset)
    assert "web_fetch" in _names(toolset)
    assert any("cannot search the web" in n for n in notices)


async def test_drawing_turned_off_opens_no_image_provider(engine, monkeypatch):
    opened: list[bool] = []
    monkeypatch.setattr(engine, "_open_image_studio", lambda s: opened.append(True) or True)

    toolset = await engine._setup_tools({"disabled_tools": json.dumps(["generate_image"])})

    assert opened == []
    assert "generate_image" not in _names(toolset)


def test_the_session_forgets_its_tools(engine):
    engine._files = object()
    engine._web = object()
    engine._disabled_tools = frozenset({"read"})

    engine._forget_session()

    assert engine._files is None and engine._web is None
    assert engine._disabled_tools == frozenset()


def test_paths_in_tests_stay_in_the_empty_home():
    assert all(
        str(f).startswith(str(Path.home()))
        for f in __import__(
            "roomkit_assistant.file_tools", fromlist=["default_folders"]
        ).default_folders()
    )


def test_the_session_panel_groups_each_tool_by_where_it_comes_from(engine):
    infos: list[dict] = []
    engine.session_info.connect(infos.append)
    tools = [
        {"name": "read", "description": "Read"},
        {"name": "app_open", "description": "Open"},
        {"name": "someone_elses", "description": "?"},
    ]

    engine._emit_session_info(
        provider="openai", model="m", tools=tools, skills_registry=None, mode="text", models=[]
    )

    groups = {t["name"]: t["group"] for t in infos[-1]["tools"]}
    assert groups == {"read": "Files", "app_open": "Desktop", "someone_elses": "Other tools"}
