"""The default personality follows the user's own while it is edited."""

from __future__ import annotations

import json

import pytest
import shiboken6

from roomkit_assistant.constants import ATTITUDE_PRESETS
from roomkit_assistant.settings import _DEFAULTS
from roomkit_assistant.widgets.settings.conversation_page import ConversationPage


@pytest.fixture
def page(qapp):
    custom = [{"name": "Pirate", "text": "Arr."}, {"name": "Calm", "text": "Slowly."}]
    page = ConversationPage(
        {**_DEFAULTS, "custom_attitudes": json.dumps(custom), "selected_attitude": "Pirate"}
    )
    yield page
    shiboken6.delete(page)


def _edit(page: ConversationPage, index: int) -> None:
    page.attitudes._show_edit(len(ATTITUDE_PRESETS) + index)


def test_renaming_the_chosen_personality_keeps_it_chosen(page):
    # The first key typed in its name set the default back to "None".
    _edit(page, 0)
    for name in ("Pirat", "", "C", "Captain"):
        page.attitudes._name_edit.setText(name)

    assert page.get_settings()["selected_attitude"] == "Captain"
    assert page.personality_preview.text() == "Arr."


def test_editing_another_personality_changes_nothing_to_the_choice(page):
    _edit(page, 1)
    page.attitudes._name_edit.setText("Quiet")
    assert page.get_settings()["selected_attitude"] == "Pirate"

    page.attitude_combo.setCurrentIndex(0)
    page.attitudes._add_attitude()
    page.attitudes._name_edit.setText("New")
    assert page.get_settings()["selected_attitude"] == ""


def test_removing_the_chosen_personality_leaves_none(page):
    page.attitudes._att_list.setCurrentRow(len(ATTITUDE_PRESETS))
    page.attitudes._remove_attitude()
    assert page.get_settings()["selected_attitude"] == ""


def test_a_personality_never_filled_in_is_not_saved(page):
    page.attitudes._add_attitude()
    names = [a["name"] for a in json.loads(page.get_settings()["custom_attitudes"])]
    assert names == ["Pirate", "Calm"]
