"""A conversation keeps what its last session ran, for the panel once it is over."""

import sqlite3

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel

from roomkit_assistant.conversations import Conversation, ConversationStore
from roomkit_assistant.engine_state import EngineState
from roomkit_assistant.widgets.main_window import MainWindow

INFO = {
    "provider": "anthropic",
    "model": "a-text-model",
    "mode": "text",
    "models": [
        {
            "role": "Conversation · LLM",
            "provider": "anthropic",
            "model": "a-text-model",
            "description": "",
        }
    ],
    "tools": [{"name": "check_weather", "description": "Look up the forecast"}],
    "skills": [],
}


def message(text, role="user"):
    return {"kind": "message", "role": role, "text": text, "speaker": ""}


def test_details_survive_a_restart_and_older_catalogues_gain_them():
    store = ConversationStore()
    old = Conversation()
    old.update([message("Before details existed")])
    store.save(old)
    # A catalogue written before the column: its rows open with no details.
    with sqlite3.connect(store.path) as connection:
        connection.execute("ALTER TABLE ui_conversations DROP COLUMN details")
    assert ConversationStore().get(old.id).details == {}

    talked = Conversation()
    talked.update([message("Quel temps fait-il ?")])
    talked.details = {"info": INFO, "cost": {"cost_usd": 0.0123}, "attitude": "Warm"}
    store.save(talked)
    restarted = ConversationStore()
    assert restarted.get(talked.id).details == talked.details
    assert restarted.get(old.id).details == {}
    assert restarted.get(old.id).entries == old.entries


def test_damaged_details_never_keep_a_conversation_from_opening():
    store = ConversationStore()
    conversation = Conversation()
    conversation.update([message("Still readable")])
    store.save(conversation)
    for damaged, expected in (
        ("not json", {}),
        ('["info"]', {}),
        ('{"info": "text"}', {}),
        (
            '{"info": {}, "cost": {"cost_usd": "free"}, "attitude": 3}',
            {"info": {}},
        ),
    ):
        with sqlite3.connect(store.path) as connection:
            connection.execute(
                "UPDATE ui_conversations SET details=? WHERE id=?", (damaged, conversation.id)
            )
        opened = ConversationStore().get(conversation.id)
        assert opened.entries == conversation.entries
        assert opened.details == expected


def test_a_finished_conversation_shows_its_last_session(qtbot):
    window = MainWindow()
    qtbot.addWidget(window, before_close_func=lambda w: w._engine._set_state(EngineState.IDLE))
    window.resize(420, 600)
    window.show()
    header = window._header
    assert header._details.isHidden()

    window._history.prepare({}, typed=True)
    window._engine._state = EngineState.CONNECTING
    window._engine.state_changed.emit(EngineState.CONNECTING)
    # Usage may be reported before the session says what it runs.
    window._engine.session_cost.emit({"input_tokens": 1200, "output_tokens": 500})
    window._engine.session_info.emit(INFO)
    window._engine.attitude_changed.emit("Warm and concise")
    window._engine._state = EngineState.ACTIVE
    window._engine.state_changed.emit(EngineState.ACTIVE)
    window._engine.transcription.emit("Quel temps fait-il ?", "user", True, "")
    window._engine.session_cost.emit(
        {"input_tokens": 2400, "output_tokens": 900, "cost_usd": 0.0123}
    )
    assert header._details.isHidden()  # the session bar has its own while it runs

    window._engine._state = EngineState.IDLE
    window._engine.state_changed.emit(EngineState.IDLE)
    assert not header.isHidden()
    assert not header._details.isHidden()
    conversation_id = window._history.current.id

    # Another conversation, then this one again from the history.
    window._history.new()
    assert header._details.isHidden()
    window._history.select(conversation_id)
    assert not header._details.isHidden()

    QTest.keyClick(header._details, Qt.Key_Space)
    drawer = window._session_drawer
    qtbot.waitUntil(lambda: drawer.pos().x() == 0)
    assert drawer._mode.text() == "Last session · Text conversation"
    assert "Anthropic · a-text-model" in drawer.findChild(QLabel, "sessionModelName").text()
    assert drawer._usage_heading.text() == "Usage"
    assert "$0.0123" in drawer._usage.text()
    assert "3.3k tok" in drawer._usage.text()
    assert "Warm and concise" in drawer._attitude.text()
    assert drawer._groups and drawer._groups[0][1][0].toggle.toolTip()
    QTest.keyClick(drawer._close, Qt.Key_Escape)
    qtbot.waitUntil(drawer.isHidden)
    assert header._details.hasFocus()

    # The next session starts from an empty panel, not from the last one's.
    window._engine._state = EngineState.CONNECTING
    window._engine.state_changed.emit(EngineState.CONNECTING)
    assert drawer._mode.text() == "Session is starting…"
    assert drawer._usage_heading.text() == "Usage so far"
    assert header._details.isHidden()


def test_a_session_that_never_says_what_it_runs_keeps_the_last_details(qtbot):
    window = MainWindow()
    qtbot.addWidget(window, before_close_func=lambda w: w._engine._set_state(EngineState.IDLE))
    window._history.prepare({}, typed=True)
    window._history.current.details = {"info": INFO}
    window._engine._state = EngineState.CONNECTING
    window._engine.state_changed.emit(EngineState.CONNECTING)
    window._engine.session_cost.emit({"input_tokens": 10, "output_tokens": 5})
    window._engine._state = EngineState.ERROR
    window._engine.state_changed.emit(EngineState.ERROR)
    assert window._history.current.details == {"info": INFO}
    assert not window._header._details.isHidden()
