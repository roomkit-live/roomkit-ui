"""The file tools reach the chosen folders and nothing else."""

import json
from pathlib import Path

import pytest
from roomkit import ToolRefusedError

from roomkit_assistant import file_tools
from roomkit_assistant.file_tools import FILE_TOOL_NAMES, FileTools

ALL = frozenset(FILE_TOOL_NAMES)


@pytest.fixture
def home() -> Path:
    home = Path.home()
    (home / "Downloads").mkdir(parents=True)
    (home / "Documents" / "pdf").mkdir(parents=True)
    (home / ".ssh").mkdir()
    (home / ".ssh" / "id").write_text("secret")
    (home / "Downloads" / "notes.txt").write_text("hello\n")
    return home.resolve()


def _settings(*folders: Path) -> dict:
    return {"file_tool_folders": json.dumps([str(f) for f in folders])}


async def test_the_chosen_folders_are_read_and_nothing_else(home):
    tools = await FileTools.create(_settings(home / "Downloads", home / "Documents"), ALL)
    assert tools is not None

    listed = await tools.call("list", {"path": str(home / "Documents")})
    read = await tools.call("read", {"path": str(home / "Downloads" / "notes.txt")})

    assert "pdf" in listed
    assert "hello" in read
    for outside in (home / ".ssh" / "id", home, Path("Downloads/notes.txt")):
        with pytest.raises(ToolRefusedError):
            await tools.call("read", {"path": str(outside)})


async def test_each_description_names_the_folders(home):
    tools = await FileTools.create(_settings(home / "Downloads"), frozenset({"list"}))
    assert tools is not None

    (definition,) = tools.definitions

    assert definition["name"] == "list"
    assert definition["type"] == "function"
    assert definition["description"].endswith(
        f"Folders you may use, with absolute paths: {home / 'Downloads'}."
    )


async def test_only_the_wanted_tools_are_built(home):
    tools = await FileTools.create(
        _settings(home / "Downloads"), frozenset({"read", "web_search"})
    )

    assert tools is not None
    assert [d["name"] for d in tools.definitions] == ["read"]
    assert tools.serves("read") and not tools.serves("list")


async def test_no_reachable_folder_declares_no_tool(home):
    assert await FileTools.create(_settings(home / "Gone"), ALL) is None
    assert await FileTools.create({"file_tool_folders": "[]"}, ALL) is None
    assert await FileTools.create(_settings(home / "Downloads"), frozenset()) is None


async def test_a_missing_folder_is_left_out(home):
    tools = await FileTools.create(_settings(home / "Gone", home / "Downloads"), ALL)

    assert tools is not None
    assert tools.folders == [home / "Downloads"]


async def test_the_home_folder_chosen_whole_opens_it(home):
    tools = await FileTools.create(_settings(home), ALL)
    assert tools is not None

    assert "secret" in await tools.call("read", {"path": str(home / ".ssh" / "id")})


def test_an_empty_setting_reads_the_default_folders(home):
    defaults = file_tools.default_folders()

    assert file_tools.chosen_folders({}) == defaults
    assert file_tools.chosen_folders({"file_tool_folders": ""}) == defaults
    assert file_tools.chosen_folders({"file_tool_folders": "[]"}) == []
    assert file_tools.chosen_folders({"file_tool_folders": "not json"}) == defaults


def test_the_stored_value_round_trips(home):
    folders = [home / "Downloads", home / "Documents"]

    assert file_tools.chosen_folders({"file_tool_folders": file_tools.stored(folders)}) == folders


async def test_a_download_is_filed_in_a_folder_made_for_it(home):
    tools = await FileTools.create(_settings(home / "Downloads", home / "Documents"), ALL)
    assert tools is not None
    downloads, documents = home / "Downloads", home / "Documents"

    await tools.call(
        "move",
        {"source": str(downloads / "notes.txt"), "destination": str(documents / "txt" / "n.txt")},
    )
    made = await tools.call("make_directory", {"path": str(documents / "kept")})
    await tools.call(
        "copy", {"source": str(documents / "txt" / "n.txt"), "destination": str(downloads / "c")}
    )

    assert (documents / "txt" / "n.txt").read_text() == "hello\n"
    assert not (downloads / "notes.txt").exists()
    assert (documents / "kept").is_dir() and "kept" in made
    assert (downloads / "c").read_text() == "hello\n"


async def test_nothing_is_moved_outside_the_folders_nor_overwritten(home):
    tools = await FileTools.create(_settings(home / "Downloads"), ALL)
    assert tools is not None
    downloads = home / "Downloads"
    (downloads / "other.txt").write_text("other\n")

    for arguments in (
        {"source": str(downloads / "notes.txt"), "destination": str(home / "notes.txt")},
        {"source": str(home / ".ssh" / "id"), "destination": str(downloads / "id")},
        {"source": str(downloads / "notes.txt"), "destination": str(downloads / "other.txt")},
    ):
        with pytest.raises(ToolRefusedError):
            await tools.call("move", arguments)
    with pytest.raises(ToolRefusedError):
        await tools.call("trash", {"path": str(home / ".ssh" / "id")})

    assert (downloads / "notes.txt").read_text() == "hello\n"
    assert (downloads / "other.txt").read_text() == "other\n"
    assert (home / ".ssh" / "id").read_text() == "secret"


def test_the_changes_are_session_tools_and_the_reading_is_not():
    from roomkit_assistant.toolset import SESSION_TOOLS

    assert set(file_tools.FILE_CHANGE_TOOL_NAMES) <= SESSION_TOOLS
    assert not {"list", "read", "pdf_read"} & SESSION_TOOLS
