"""Voice cues ([laughs], <whisper>, [pause]) show in the chat as stage
directions: muted italics without their marks, a pause as "…"."""

from __future__ import annotations

import time

import pytest
from PySide6.QtWidgets import QApplication

import roomkit_assistant.widgets.chat_bubble as bubble_mod
from roomkit_assistant import audio_cues
from roomkit_assistant.theme import colors
from roomkit_assistant.widgets.chat_view import ChatView


@pytest.mark.parametrize(
    ("text", "labels"),
    [
        # Seen in real replies: ElevenLabs, Gemini, Vui.
        ("Oh [laughs] okay, [whispers] here it is", ["laughs", "whispers"]),
        ("[excited] Yes! [pause] Then [smiles]", ["excited", "pause", "smiles"]),
        ("[laugh ] [sigh] [breath] [lip smack] [rolls dice]", None),
        ("[Laughs] once", ["laughs"]),
        # Gemini 3.8, Fish Audio, Voxtral.
        ("<laugh> and <whisper>hush</whisper>", ["laugh", "whisper", ""]),
        ("[emotion=happy] [pace=slow] go", ["happy", "slow"]),
    ],
)
def test_the_cues_of_each_tts_are_found(text, labels):
    found = [cue.label for cue in audio_cues.cues(text)]
    if labels is None:
        assert found == ["laugh", "sigh", "breath", "lip smack", "rolls dice"]
    else:
        assert found == labels


@pytest.mark.parametrize(
    "text",
    [
        "See [Bell Outage Check](https://bell.ca)",
        "See [the guide][ref] and [ref]: https://example.com",
        "- [x] done and [ ] open",
        "A heading [Internet troubleshooting tools]",
        "Generic List<T> and <p> stay text",
        "[a b c d e f] is no cue",
    ],
)
def test_links_boxes_and_other_brackets_stay_text(text):
    assert list(audio_cues.cues(text)) == []


def test_a_pause_shows_as_an_ellipsis_and_a_cue_as_muted_italics():
    shown = audio_cues.to_html("l'heure [sighs] & [short pause] <b>", "#999")
    assert shown == (
        'l\'heure <span style="color:#999; font-style:italic;">sighs</span> &amp; '
        '<span style="color:#999; font-style:italic;">…</span> &lt;b&gt;'
    )


def test_without_cues_leaves_the_words_said():
    assert audio_cues.without_cues("Oh [laughs] okay, [whispers] here") == "Oh okay, here"


def test_a_finished_reply_shows_its_cues_and_keeps_links_and_code(qapp):
    c = colors()
    rendered = bubble_mod._markdown_to_html(
        "Ha [laughs] see [the map](https://example.com) and `[laughs]` **[pause]** done", c
    )
    muted = f'<span style="color:{c["TEXT_SECONDARY"]}; font-style:italic;">'
    assert f"{muted}laughs</span>" in rendered
    assert f"{muted}…</span>" in rendered
    assert 'href="https://example.com"' in rendered and ">the map</a>" in rendered
    # Inside code, the model meant the marks themselves.
    assert "[laughs]</code>" in rendered
    assert "" not in rendered


def _pump_until(condition, timeout_s=3.0):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if condition():
            return True
        time.sleep(0.005)
    return False


def test_the_reveal_never_shows_a_cue_s_marks(qapp, monkeypatch):
    monkeypatch.setattr(bubble_mod, "_STREAM_WORD_MS", 5)
    monkeypatch.setattr(bubble_mod, "_STREAM_CATCHUP_MS", 5)
    reply = "Bon [short pause] alors [laughs] voilà la suite de la réponse"
    view = ChatView()
    try:
        view.add_transcription(reply, "assistant", True)
        bubble = view._bubbles()[-1]
        seen: list[str] = []
        assert _pump_until(lambda: seen.append(bubble._label.text()) or bubble.finalized)
        assert not any("[short" in text or "pause]" in text for text in seen)
        assert any("…</span>" in text for text in seen)
        assert bubble.text() == reply  # the history keeps what the model wrote
    finally:
        view.deleteLater()


def test_a_title_is_asked_from_the_words_said():
    from roomkit_assistant.conversation_titles import title_transcript

    entries = [
        {"kind": "message", "role": "user", "text": "Peux-tu vérifier mon modem Bell"},
        {"kind": "message", "role": "assistant", "text": "Bien sûr [laughs] je regarde"},
    ]
    assert title_transcript(entries).endswith("assistant: Bien sûr je regarde")
