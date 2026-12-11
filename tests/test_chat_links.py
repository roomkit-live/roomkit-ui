"""An address in a reply is a link a click opens in the browser."""

import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

import roomkit_assistant.widgets.chat_bubble as bubble_mod
from roomkit_assistant.theme import colors
from roomkit_assistant.widgets.chat_view import ChatView


def test_a_bare_address_becomes_a_link_but_not_in_code():
    html = bubble_mod._markdown_to_html(
        "See https://www.example.com/report. Or [the docs](https://docs.example.com) "
        "or `https://code.example.com`",
        colors(),
    )

    assert 'href="https://www.example.com/report"' in html
    assert 'href="https://www.example.com/report."' not in html
    assert 'href="https://docs.example.com"' in html
    assert 'href="https://code.example.com"' not in html


def test_only_web_and_mail_addresses_open(qapp, monkeypatch):
    opened: list[str] = []
    monkeypatch.setattr(
        bubble_mod.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()) or True
    )

    assert bubble_mod.open_link("https://example.com/a")
    assert bubble_mod.open_link("mailto:someone@example.com")
    for refused in ("file:///etc/passwd", "javascript:alert(1)", "roomkit://x", "not a url"):
        assert not bubble_mod.open_link(refused)

    assert opened == ["https://example.com/a", "mailto:someone@example.com"]


def test_a_finished_reply_lets_its_links_be_clicked(qapp, monkeypatch):
    monkeypatch.setattr(bubble_mod, "_STREAM_WORD_MS", 5)
    monkeypatch.setattr(bubble_mod, "_STREAM_CATCHUP_MS", 5)
    view = ChatView()
    try:
        view.add_transcription("Here: https://example.com", "assistant", True)
        bubble = view._bubbles()[-1]
        deadline = time.monotonic() + 3
        while not bubble.finalized and time.monotonic() < deadline:
            QApplication.processEvents()
            time.sleep(0.005)

        flags = bubble._label.textInteractionFlags()
        assert flags & Qt.LinksAccessibleByMouse
        assert flags & Qt.TextSelectableByMouse
        assert 'href="https://example.com"' in bubble._label.text()
    finally:
        view.deleteLater()


def test_assistant_followup_wraps_a_copyable_path_during_another_reply(qtbot):
    view = ChatView()
    qtbot.addWidget(view)
    from roomkit_assistant.theme import get_stylesheet

    view.setStyleSheet(get_stylesheet("dark"))
    view.resize(320, 480)
    path = "/Projects/" + "a" * 220
    view.add_text_reply("Un instant", False)
    view.add_assistant_followup(f"Dev a trouvé le fichier `{path}`.")
    view.add_text_reply("Voilà la réponse à la deuxième question.", True)
    view.show()
    first, followup = view._bubbles()
    qtbot.waitUntil(lambda: followup._label.viewport().width() > 0)
    document = followup._label.document()
    assert path in document.toPlainText()
    assert document.firstBlock().layout().lineCount() > 2
    assert view.horizontalScrollBar().maximum() == 0
    assert followup._label.horizontalScrollBar().maximum() == 0
    assert followup._label.verticalScrollBar().maximum() == 0
    assert first.text() == "Voilà la réponse à la deuxième question."
