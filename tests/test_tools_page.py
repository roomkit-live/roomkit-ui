"""Integrations → Tools: a switch per app tool, the file tools' folders and the
web search's service, saved when Settings closes."""

import json
from pathlib import Path

import pytest
import shiboken6

from roomkit_assistant import desktop_events, tool_catalog
from roomkit_assistant.settings import load_settings, save_settings
from roomkit_assistant.widgets.settings.integrations_page import IntegrationsPage
from roomkit_assistant.widgets.settings.tools_page import ToolsPage


@pytest.fixture
def page(qapp):
    page = ToolsPage(load_settings())
    yield page
    shiboken6.delete(page)


def test_every_tool_starts_on(page):
    assert set(page.toggles) == {entry.name for entry in tool_catalog.CATALOG}
    assert all(toggle.isChecked() for toggle in page.toggles.values())
    assert json.loads(page.get_settings()["disabled_tools"]) == []


def test_a_tool_turned_off_stays_off_after_a_save_and_reload(qapp, page):
    page.toggles["web_search"].setChecked(False)
    page.toggles["clipboard_paste"].setChecked(False)

    save_settings(page.get_settings())
    reloaded = ToolsPage(load_settings())

    try:
        assert not reloaded.toggles["web_search"].isChecked()
        assert not reloaded.toggles["clipboard_paste"].isChecked()
        assert reloaded.toggles["read"].isChecked()
    finally:
        shiboken6.delete(reloaded)


def test_a_name_this_release_does_not_know_stays_off(qapp):
    page = ToolsPage({"disabled_tools": '["a_later_tool", "read"]'})
    try:
        page.toggles["read"].setChecked(True)

        assert json.loads(page.get_settings()["disabled_tools"]) == ["a_later_tool"]
    finally:
        shiboken6.delete(page)


def test_untouched_default_folders_stay_empty(page):
    assert page.get_settings()["file_tool_folders"] == ""


def test_a_removed_folder_and_an_added_one_are_saved(page, monkeypatch, tmp_path):
    first = page.folders[0]
    page._remove(first)
    monkeypatch.setattr(
        "roomkit_assistant.widgets.settings.tools_page.QFileDialog.getExistingDirectory",
        lambda *args: str(tmp_path),
    )
    page._browse()

    saved = json.loads(page.get_settings()["file_tool_folders"])

    assert str(first) not in saved
    assert saved[-1] == str(tmp_path)
    assert Path(saved[-1]) in page.folders


def test_removing_every_folder_saves_none(page):
    for folder in list(page.folders):
        page._remove(folder)

    assert json.loads(page.get_settings()["file_tool_folders"]) == []


def test_the_openai_model_is_asked_for_openai_only(page):
    assert not page.search_model.isEnabled()

    page.search_provider.setCurrentIndex(page.search_provider.findData("openai"))
    page.search_model.setText(" gpt-web ")

    assert page.search_model.isEnabled()
    settings = page.get_settings()
    assert settings["web_search_provider"] == "openai"
    assert settings["web_search_openai_model"] == "gpt-web"


def test_integrations_saves_the_tools_tab(qapp):
    page = IntegrationsPage(load_settings())
    try:
        page.tools.toggles["timer_start"].setChecked(False)

        assert json.loads(page.get_settings()["disabled_tools"]) == ["timer_start"]
        page.tabs._select(3)
        page.reveal_search_target("tools.add_folder")
    finally:
        shiboken6.delete(page)


def test_desktop_events_start_off(page):
    saved = page.get_settings()
    assert saved[desktop_events.DOWNLOADS_SETTING] is False
    assert saved[desktop_events.DOWNLOADS_FOLDER_SETTING] == ""
    assert saved[desktop_events.FOLDER_SETTING] == ""


def test_desktop_events_turned_on_are_kept_after_a_save_and_reload(
    qapp, page, monkeypatch, tmp_path
):
    page.downloads_events.setChecked(True)
    folders = iter([str(tmp_path / "Inbox"), str(tmp_path / "Events")])
    monkeypatch.setattr(
        "roomkit_assistant.widgets.settings.tools_page.QFileDialog.getExistingDirectory",
        lambda *args, **kwargs: next(folders),
    )
    page.change_downloads.click()
    page.events_folder_button.click()

    save_settings(page.get_settings())
    reloaded = ToolsPage(load_settings())

    try:
        assert reloaded.downloads_events.isChecked()
        assert reloaded.get_settings()[desktop_events.DOWNLOADS_FOLDER_SETTING] == str(
            tmp_path / "Inbox"
        )
        assert reloaded.get_settings()[desktop_events.FOLDER_SETTING] == str(tmp_path / "Events")
        reloaded.events_folder_button.click()  # Remove
        assert reloaded.get_settings()[desktop_events.FOLDER_SETTING] == ""
    finally:
        shiboken6.delete(reloaded)
