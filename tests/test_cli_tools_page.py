"""The settings page ↔ QSettings round-trip for CLI tool declarations.

The panel has no Save button — it persists on close from whatever the page
kept in memory — so the live sync and the settings slice are the contract.
"""

import json

import pytest
from PySide6.QtWidgets import QLabel

from roomkit_assistant.settings import load_settings, save_settings
from roomkit_assistant.widgets.settings.cli_tools_page import _CliToolsPage


@pytest.fixture
def page(qapp):
    return _CliToolsPage({})


def test_a_declared_tool_survives_a_save_and_reload(page):
    page._add_tool()
    page._name_edit.setText("gh")
    page._command_edit.setText("gh")
    page._env_edit.setPlainText("GH_PAGER=cat")
    page._description_edit.setText("GitHub CLI")

    save_settings(page.get_settings())

    reloaded = json.loads(load_settings()["cli_tools"])
    # The id keys the tool's env secrets in the keyring: minted once, kept.
    assert reloaded[0].pop("id") == page._tools[0]["id"]
    assert reloaded == [
        {
            "enabled": True,
            "name": "gh",
            "command": "gh",
            "env": "GH_PAGER=cat",
            "description": "GitHub CLI",
            "seed_help": True,
            "help_depth": 2,
            "timeout": 10.0,
        }
    ]


def test_a_human_name_shows_what_the_assistant_will_actually_call(page):
    # The derived name is what the model receives, so it has to be on screen —
    # deriving in silence leaves the user unable to explain a failing call.
    page._add_tool()
    page._name_edit.setText("GitHub CLI")

    assert page._name_status.text() == "The assistant calls this: github_cli"
    # The list keeps the name as typed — only the function name is derived.
    assert page.catalog.rows[0].title.text() == "GitHub CLI"


def test_a_name_with_nothing_usable_in_it_is_called_out(page):
    page._add_tool()
    page._name_edit.setText("!!!")

    assert "Unusable name" in page._name_status.text()


def test_editing_a_field_syncs_to_the_model_without_a_save_button(page):
    page._add_tool()
    page._name_edit.setText("gh")

    assert page._tools[0]["name"] == "gh"
    assert page.catalog.rows[0].title.text() == "gh"


def test_populating_the_form_does_not_clobber_a_sibling_declaration(page):
    # _show_edit must block signals while it populates, or _sync_to_model
    # fires mid-populate and writes row 0's widgets into row 1.
    page._add_tool()
    page._name_edit.setText("first")
    page._add_tool()
    page._name_edit.setText("second")

    page._show_edit(0)

    assert [t["name"] for t in page._tools] == ["first", "second"]


def test_a_disabled_tool_says_so_in_the_list(page):
    page._add_tool()
    page._name_edit.setText("gh")
    page._enabled_check.setChecked(False)

    assert page.catalog.rows[0].title.text() == "gh"
    assert "Disabled" in page.catalog.rows[0].accessibleName()


def test_the_command_field_reports_a_resolved_binary(page):
    page._add_tool()
    page._command_edit.setText("echo")

    assert page._command_status.text().endswith("/echo")


def test_the_command_field_reports_a_binary_it_cannot_find(page):
    page._add_tool()
    page._command_edit.setText("definitely-not-a-real-binary-xyz")

    assert "Not found" in page._command_status.text()


def test_an_env_line_that_is_not_a_pair_is_called_out(page):
    # A dropped line is a variable the CLI never receives, which looks exactly
    # like one it received and ignored unless the page says otherwise.
    page._add_tool()
    page._env_edit.setPlainText("LUGE_CLI_JSON 1")

    assert "Ignored, needs KEY=VALUE: LUGE_CLI_JSON 1" in page._env_status.text()


def test_the_env_field_names_what_it_sets_without_showing_the_values(page):
    page._add_tool()
    page._env_edit.setPlainText("LUGE_CLI_JSON=1\nTOKEN=s3cret")

    assert page._env_status.text() == "Sets: LUGE_CLI_JSON, TOKEN"


def test_removing_a_tool_drops_it_from_both_model_and_list(page):
    page._add_tool()
    page._name_edit.setText("gh")

    page.catalog.rows[0].remove_button.click()

    assert page._tools == []
    assert len(page.catalog.rows) == 0


def test_help_depth_hides_when_seeding_is_off(page):
    page._add_tool()
    page._seed_help_check.setChecked(False)

    assert page._tools[0]["seed_help"] is False
    assert not page._help_depth_spin.isVisible()


def test_the_page_says_what_declaring_a_cli_grants(page):
    # The argv never meets a shell, but the CLI itself can run code, and the
    # model choosing its arguments reads text it did not write.
    texts = [label.text() for label in page.findChildren(QLabel)]

    assert any("any arguments the assistant chooses" in t for t in texts)
