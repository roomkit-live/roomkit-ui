"""A typed phrase is checked before anything listens, and says what is missing."""

from __future__ import annotations

import pytest
from roomkit.local_models import find_local_model

from roomkit_assistant import model_catalog
from roomkit_assistant.wakeword import phrase as wake_phrase
from roomkit_assistant.wakeword.controller import WakeWordNotReadyError, build_listener
from roomkit_assistant.widgets.settings.wakeword_page import _SENSITIVITY


@pytest.fixture
def ready(monkeypatch, tmp_path):
    """Everything the wake word needs is installed (no real model)."""
    monkeypatch.setattr(model_catalog, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(wake_phrase, "unavailable_reason", lambda _: None)
    folder = model_catalog.wakeword_model_path()
    folder.mkdir(parents=True)
    for name in model_catalog._WAKEWORD_FILES:
        (folder / name).write_bytes(b"x")


@pytest.mark.parametrize("phrase", ["salut marcel", "Dis-moi Nova", "Hey Nova, OK Nova"])
def test_french_words_make_a_phrase(ready, phrase):
    assert wake_phrase.phrase_error(phrase) is None
    assert wake_phrase.not_ready_reason(phrase) is None


@pytest.mark.parametrize(
    ("phrase", "said"),
    [("", "Type a wake phrase"), (" , ", "Type a wake phrase"), ("hey nova, ok", "too short")]
    + [("salut R2D2", "in words only")],
)
def test_what_cannot_be_heard_is_refused_with_its_reason(ready, phrase, said):
    assert said in (wake_phrase.phrase_error(phrase) or "")
    with pytest.raises(WakeWordNotReadyError, match=said):
        build_listener({"wakeword_phrases": phrase}, source=None)


def test_a_missing_model_or_component_is_named(ready, monkeypatch):
    model_catalog.delete_wakeword_model()
    assert wake_phrase.not_ready_reason("salut marcel") == "Download the wake word model."
    monkeypatch.setattr(wake_phrase, "unavailable_reason", lambda _: "Install sherpa-onnx.")
    assert wake_phrase.not_ready_reason("salut marcel") == "Install sherpa-onnx."


def test_each_sensitivity_offered_has_its_distance_in_order(ready):
    distances = [wake_phrase.MAX_DISTANCE[value] for _title, value, _hint in _SENSITIVITY]
    assert distances == sorted(distances)
    assert len(distances) == len(wake_phrase.MAX_DISTANCE)


def test_every_phrase_and_the_sensitivity_reach_the_recognizer(ready, monkeypatch):
    from roomkit.voice import SherpaOnnxWakeWordDetector

    asked = {}

    def kroko_fr(phrases, config, *, directory):
        asked.update(phrases=phrases, distance=config.max_distance, directory=directory)

    monkeypatch.setattr(SherpaOnnxWakeWordDetector, "kroko_fr", kroko_fr)
    wake_phrase.load_detector("Hey Nova, OK Nova", "cautious")
    assert asked == {
        "phrases": ["Hey Nova", "OK Nova"],
        "distance": wake_phrase.MAX_DISTANCE["cautious"],
        "directory": model_catalog.wakeword_model_path(),
    }


def test_the_model_is_the_one_roomkit_s_detector_is_made_for():
    files = find_local_model("zipformer-fr-kroko-2025-08-06").files
    archive = model_catalog.WAKEWORD_ARCHIVE
    assert [(f.url, f.sha256) for f in files] == [(archive.url, archive.sha256)]
