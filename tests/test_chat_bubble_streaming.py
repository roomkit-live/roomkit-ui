"""Assistant text rolls out word by word, whatever the provider's cadence.

Gemini trickles its transcript, Grok/OpenAI hand it over in a few big
chunks with an early final.  Snapping updates and finals into place is
what killed the rolling-text feel — the reveal now owns the pacing and a
final waits for the animation before rendering markdown.
"""

import time

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

import roomkit_assistant.widgets.chat_bubble as bubble_mod
from roomkit_assistant.widgets.chat_view import ChatView

LONG = "Salut ! Ça va super bien merci et je suis prêt à plonger dans l'action avec toi."
REPLY = "Hi! I'm doing great, thanks, and ready to jump into the action with you."


def _pump_until(condition, timeout_s=3.0):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if condition():
            return True
        time.sleep(0.005)
    return False


def _fast(monkeypatch):
    monkeypatch.setattr(bubble_mod, "_STREAM_WORD_MS", 5)
    monkeypatch.setattr(bubble_mod, "_STREAM_CATCHUP_MS", 5)


def test_final_only_assistant_text_still_rolls_out(qapp, monkeypatch):
    """The Grok shape: full transcript arrives as one final, no partials."""
    _fast(monkeypatch)
    view = ChatView()
    try:
        view.add_transcription(LONG, "assistant", True)
        bubble = view._bubbles()[-1]

        # Not snapped into place: the reveal is running, words still pending.
        assert bubble.finalized is False
        assert len(bubble._label.text().split()) < len(LONG.split())

        # The animation completes, then the real finalization runs (markdown).
        assert _pump_until(lambda: bubble.finalized)
        assert bubble.text() == LONG
    finally:
        view.deleteLater()


def test_growing_partials_extend_the_reveal_without_snapping(qapp, monkeypatch):
    _fast(monkeypatch)
    view = ChatView()
    try:
        view.add_transcription("Salut ! Ça va", "assistant", False)
        bubble = view._reply
        view.add_transcription(LONG, "assistant", False)

        # The fuller update must not snap the whole text into the label.
        assert len(bubble._label.text().split()) < len(LONG.split())

        view.add_transcription(LONG, "assistant", True)
        assert _pump_until(lambda: bubble.finalized)
        assert bubble.text() == LONG
    finally:
        view.deleteLater()


def test_user_bubbles_finalize_immediately(qapp):
    view = ChatView()
    try:
        view.add_transcription("Salut, comment ça va ?", "user", True)
        bubble = view._bubbles()[-1]
        assert bubble.finalized is True
        assert bubble.text() == "Salut, comment ça va ?"
    finally:
        view.deleteLater()


def _assistant_bubbles(view):
    return [b for b in view._bubbles() if b.role == "assistant"]


def test_a_cut_keeps_what_the_voice_had_said_with_a_marker(qapp, monkeypatch):
    """Not the words it was going to say: those of the audio that played."""
    monkeypatch.setattr(bubble_mod, "_STREAM_WORD_MS", 10_000)  # reveal frozen mid-way
    view = ChatView()
    try:
        view.add_transcription(REPLY, "assistant", True)
        assistant = view._bubbles()[-1]
        assert assistant.finalized is False  # still revealing

        heard = len("Hi! I'm doing great,") * bubble_mod._SPOKEN_MS_PER_CHAR
        view.interrupt_reply(heard)

        assert assistant.finalized is True  # snapped, not left rolling
        assert assistant.text() == "Hi! I'm doing great…"
        assert assistant._interrupted_label.isHidden() is False
    finally:
        view.deleteLater()


def test_a_cut_not_measured_keeps_what_the_time_spoken_said(qapp, monkeypatch):
    """Realtime: roomkit does not say how much played.  Gemini writes ahead of
    its voice and the reveal catches up past it: the time spoken stands for it."""
    _fast(monkeypatch)
    view = ChatView()
    try:
        view.add_transcription(REPLY, "assistant", False)
        reply = view._reply
        assert _pump_until(lambda: reply._label.text() == REPLY)  # all shown
        reply._stream_started = time.monotonic() - 1.5  # its voice began 1.5 s ago

        view.interrupt_reply(-1)

        assert reply.text() == "Hi! I'm doing great…"  # 1.5 s ≈ 25 characters
        assert reply._interrupted_label.isHidden() is False
    finally:
        view.deleteLater()


def test_what_a_voice_said_ends_on_a_whole_word():
    ms = bubble_mod._SPOKEN_MS_PER_CHAR
    text = "Tomorrow, it will be sunny. Then it will rain."

    assert bubble_mod._said_in(text, 0) == "Tomorrow…"  # never "…" alone
    assert bubble_mod._said_in(text, ms * len("Tomorrow, it")) == "Tomorrow, it…"
    assert bubble_mod._said_in(text, ms * len("Tomorrow, i")) == "Tomorrow…"  # no stray comma
    said = "Tomorrow, it will be sunny."
    assert bubble_mod._said_in(text, ms * len(said)) == said
    assert bubble_mod._said_in(text, ms * 1000) == text


def test_speech_over_a_reply_neither_cuts_nor_splits_it(qapp, monkeypatch):
    """Barge-in off: "Ok thanks." while the voice goes on, then the reply's final.

    The chat took the speech for a cut ("— interrupted") and the final
    opened a second bubble with the whole reply.
    """
    monkeypatch.setattr(bubble_mod, "_STREAM_WORD_MS", 10_000)  # reveal frozen mid-way
    view = ChatView()
    try:
        view.add_transcription("All right, I understand.", "assistant", False)
        reply = view._reply

        view.add_transcription("Ok thanks.", "user", False)
        assert reply.finalized is False
        assert reply._interrupted_label.isHidden() is True

        view.add_transcription(REPLY, "assistant", True)

        assert _assistant_bubbles(view) == [reply]
        assert reply.text() == REPLY
        assert reply._interrupted_label.isHidden() is True
        assert [b.text() for b in view._bubbles() if b.role == "user"] == ["Ok thanks."]
    finally:
        view.deleteLater()


def test_a_user_final_over_a_reply_keeps_both_entries(qapp, monkeypatch):
    _fast(monkeypatch)
    view = ChatView()
    try:
        view.add_transcription("Hi!", "assistant", False)
        view.add_transcription("Yes.", "user", True)
        view.add_transcription("Hi! How are you?", "assistant", True)

        (reply,) = _assistant_bubbles(view)
        assert _pump_until(lambda: reply.finalized)
        assert reply.text() == "Hi! How are you?"
    finally:
        view.deleteLater()


def test_the_words_after_a_cut_open_a_new_entry(qapp, monkeypatch):
    monkeypatch.setattr(bubble_mod, "_STREAM_WORD_MS", 10_000)
    view = ChatView()
    try:
        view.add_transcription("Tomorrow it will", "assistant", False)
        view.interrupt_reply()
        view.add_transcription("Yes?", "assistant", False)

        first, second = _assistant_bubbles(view)
        assert first._interrupted_label.isHidden() is False
        assert second.text() == "Yes?"
    finally:
        view.deleteLater()


def test_a_cut_after_the_reply_was_fully_shown_marks_nothing(qapp, monkeypatch):
    _fast(monkeypatch)
    view = ChatView()
    try:
        view.add_transcription("Done.", "assistant", True)
        (reply,) = _assistant_bubbles(view)
        assert _pump_until(lambda: reply.finalized)

        view.interrupt_reply()

        assert reply._interrupted_label.isHidden() is True
    finally:
        view.deleteLater()


def test_a_cut_after_a_reset_mid_reveal_leaves_the_deleted_bubble_alone(qapp, monkeypatch):
    """Reset deletes the revealing bubble; a barge-in must not try to snap it."""
    monkeypatch.setattr(bubble_mod, "_STREAM_WORD_MS", 10_000)  # reveal frozen mid-way
    view = ChatView()
    try:
        view.add_transcription(REPLY, "assistant", True)
        view.reset()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

        view.interrupt_reply()  # must not raise
    finally:
        view.deleteLater()


def test_normal_completion_shows_no_interrupted_marker(qapp, monkeypatch):
    _fast(monkeypatch)
    view = ChatView()
    try:
        view.add_transcription(LONG, "assistant", True)
        bubble = view._bubbles()[-1]
        assert _pump_until(lambda: bubble.finalized)
        assert bubble._interrupted_label.isHidden() is True
    finally:
        view.deleteLater()


def test_a_reply_shows_each_segment_once_around_tool_rows_and_notices(qapp, monkeypatch):
    """The sentence said before a call has its entry; the words after the call
    open the next one, without repeating it, and the reply's final adds none."""
    from roomkit_assistant.tool_events import ToolCall

    _fast(monkeypatch)
    view = ChatView()
    try:
        view.add_transcription("Je lance ça en arrière-plan.", "assistant", False)
        view.add_info("Working in the background: list the campaigns")
        view.add_transcription(
            "Je lance ça en arrière-plan. La recherche est lancée.", "assistant", False
        )
        view.add_tool_call(ToolCall("c1", "list_campaigns", "{}"))
        view.add_info("Background work done in 3 s.")
        view.add_transcription(
            "Je lance ça en arrière-plan.\n\nLa recherche est lancée.", "assistant", True
        )

        entries = _assistant_bubbles(view)
        assert _pump_until(lambda: all(bubble.finalized for bubble in entries))
        assert [bubble.text() for bubble in entries] == [
            "Je lance ça en arrière-plan.",
            "La recherche est lancée.",
        ]

        # The task's result is a reply of its own, shown whole.
        view.add_transcription("Une seule campagne : Le Trésor du Dragon.", "assistant", True)
        assert _assistant_bubbles(view)[-1].text() == "Une seule campagne : Le Trésor du Dragon."
    finally:
        view.deleteLater()


def test_the_final_after_a_tool_row_finishes_the_entry_it_follows(qapp, monkeypatch):
    from roomkit_assistant.tool_events import ToolCall

    _fast(monkeypatch)
    view = ChatView()
    try:
        view.add_transcription("Je regarde.", "assistant", False)
        view.add_tool_call(ToolCall("c1", "list_campaigns", "{}"))
        view.add_transcription("Je regarde. Une seule **campagne**.", "assistant", False)
        view.add_transcription("Je regarde.\n\nUne seule **campagne**.", "assistant", True)

        first, second = _assistant_bubbles(view)
        assert _pump_until(lambda: second.finalized)
        assert (first.text(), second.text()) == ("Je regarde.", "Une seule **campagne**.")
    finally:
        view.deleteLater()


def _rows(view):
    """The transcript in its order: ("assistant"|"user", text) and ("tool", name)."""
    from roomkit_assistant.widgets.tool_activity import ToolActivity

    rows = []
    for i in range(view._layout.count()):
        widget = view._layout.itemAt(i).widget()
        if isinstance(widget, bubble_mod.ChatBubble):
            rows.append((widget.role, widget.text()))
        elif isinstance(widget, ToolActivity):
            rows.append(("tool", widget.call.name))
    return rows


def test_words_said_after_the_user_spoke_over_a_full_duplex_reply_come_after(qapp, monkeypatch):
    """GPT-Live answers the user within the same turn: "Un drum kit… ?", the
    user's "Non, room kit", then "Ah, pardon…" — which landed in the entry
    above the user's words, and nothing said the reply was cut into."""
    _fast(monkeypatch)
    view = ChatView()
    try:
        asked = "Un drum kit, ou une batterie en français ?"
        view.add_transcription(asked, "assistant", False)
        first = view._reply

        view.talk_over_reply()
        view.add_transcription("Non, room kit", "user", True)
        view.add_transcription(f"{asked} Ah, pardon.", "assistant", False)
        view.add_transcription(f"{asked} Ah, pardon. Un room kit ?", "assistant", True)

        assert _rows(view) == [
            ("assistant", asked),
            ("user", "Non, room kit"),
            ("assistant", "Ah, pardon. Un room kit ?"),
        ]
        second = _assistant_bubbles(view)[-1]
        assert _pump_until(lambda: first.finalized and second.finalized)
        assert first._interrupted_label.isHidden() is False
        assert first.snapshot()["interrupted"] is False
        assert first.snapshot()["overlap"] is True
        assert second._interrupted_label.isHidden() is True
        view.restore(view.snapshot())
        assert _assistant_bubbles(view)[0]._interrupted_label._text.text() == "Speech overlapped"
    finally:
        view.deleteLater()


def test_talking_over_keeps_the_reply_words_revealing(qapp, monkeypatch):
    """Nothing was cut: the words already written keep their pace."""
    monkeypatch.setattr(bubble_mod, "_STREAM_WORD_MS", 10_000)  # reveal frozen mid-way
    view = ChatView()
    try:
        view.add_transcription(REPLY, "assistant", False)
        reply = view._reply

        view.talk_over_reply()

        assert reply.text() == REPLY  # not trimmed to an estimate
        assert reply._interrupted_label.isHidden() is False
        assert view._reply is None
    finally:
        view.deleteLater()


def test_talking_over_nothing_marks_nothing(qapp, monkeypatch):
    _fast(monkeypatch)
    view = ChatView()
    try:
        view.add_transcription("Done.", "assistant", True)
        (reply,) = _assistant_bubbles(view)

        view.talk_over_reply()

        assert reply._interrupted_label.isHidden() is True
    finally:
        view.deleteLater()


def test_a_tool_row_in_mid_sentence_lets_the_sentence_end_above_it(qapp, monkeypatch):
    """GPT-Live speaks on while its backend calls a tool: "Je les note et je
    mets", the row, "la fiche à jour." — the sentence was cut by the row."""
    from roomkit_assistant.tool_events import ToolCall

    _fast(monkeypatch)
    view = ChatView()
    try:
        said = "Très bien. Je les note et je mets"
        view.add_transcription(said, "assistant", False)
        view.add_tool_call(ToolCall("c1", "update_character", "{}"))
        view.add_transcription(f"{said} la fiche", "assistant", False)
        view.add_transcription(f"{said} la fiche à jour. C'est fait.", "assistant", False)
        view.add_transcription(f"{said} la fiche à jour. C'est fait.", "assistant", True)

        assert _rows(view) == [
            ("assistant", "Très bien. Je les note et je mets la fiche à jour."),
            ("tool", "update_character"),
            ("assistant", "C'est fait."),
        ]
        entries = _assistant_bubbles(view)
        assert _pump_until(lambda: all(bubble.finalized for bubble in entries))
    finally:
        view.deleteLater()


def test_a_sentence_ended_by_its_punctuation_alone_keeps_one_entry(qapp, monkeypatch):
    from roomkit_assistant.tool_events import ToolCall

    _fast(monkeypatch)
    view = ChatView()
    try:
        view.add_transcription(" Parfait, merci", "assistant", False)
        view.add_tool_call(ToolCall("c1", "seat_players", "{}"))
        view.add_transcription(" Parfait, merci.", "assistant", True)

        assert _rows(view) == [("assistant", " Parfait, merci."), ("tool", "seat_players")]
        (entry,) = _assistant_bubbles(view)
        assert _pump_until(lambda: entry.finalized)
    finally:
        view.deleteLater()


def test_words_after_a_tool_row_that_start_anew_open_their_own_entry(qapp, monkeypatch):
    from roomkit_assistant.tool_events import ToolCall

    _fast(monkeypatch)
    view = ChatView()
    try:
        view.add_transcription("Je regarde", "assistant", False)
        view.add_tool_call(ToolCall("c1", "list_campaigns", "{}"))
        view.add_transcription("Je regarde Il y en a une.", "assistant", True)

        assert _rows(view) == [
            ("assistant", "Je regarde"),
            ("tool", "list_campaigns"),
            ("assistant", "Il y en a une."),
        ]
        entries = _assistant_bubbles(view)
        assert _pump_until(lambda: all(bubble.finalized for bubble in entries))
    finally:
        view.deleteLater()


def test_a_sentence_cut_by_a_tool_row_does_not_end_above_the_user(qapp, monkeypatch):
    from roomkit_assistant.tool_events import ToolCall

    _fast(monkeypatch)
    view = ChatView()
    try:
        view.add_transcription("Je mets", "assistant", False)
        view.add_tool_call(ToolCall("c1", "update_character", "{}"))
        view.add_transcription("Oui", "user", True)
        view.add_transcription("Je mets la fiche à jour.", "assistant", True)

        assert _rows(view) == [
            ("assistant", "Je mets"),
            ("tool", "update_character"),
            ("user", "Oui"),
            ("assistant", "la fiche à jour."),
        ]
    finally:
        view.deleteLater()


def test_a_written_reply_is_closed_by_a_tool_row_as_before(qapp):
    from roomkit_assistant.tool_events import ToolCall

    view = ChatView()
    try:
        view.add_text_reply("Je regarde", False)
        reply = view._reply
        view.add_tool_call(ToolCall("c1", "list_campaigns", "{}"))

        assert view._reply_tail is None
        assert reply.finalized is True
    finally:
        view.deleteLater()


def test_spoken_headings_stay_at_conversation_size_in_live_and_saved_replies(qtbot):
    view = ChatView()
    qtbot.addWidget(view)
    text = " ## Outcome D’accord, voici le résultat."
    view.add_transcription(text, "assistant", False)
    assert view._reply._label.text() == "Outcome"
    view.talk_over_reply()
    view.add_text_reply("## Written heading", True)
    view.restore(view.snapshot())
    spoken, written = _assistant_bubbles(view)
    assert spoken.text() == text
    assert "<p>Outcome D’accord, voici le résultat.</p>" in spoken._label.text()
    assert "<h2>Written heading</h2>" in written._label.text()
