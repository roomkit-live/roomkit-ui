"""A second session reuses the cached diarization provider without failing.

roomkit keys diarization state by stream: ``reset(stream)`` needs the stream
id, and the pipeline calls it when a session's stream ends. The cache-hit path
still called ``reset()`` with no argument, so every second session with
diarization — the first to hit the cache — died on a TypeError (state ERROR).
"""

from types import SimpleNamespace

import pytest
from roomkit.voice.pipeline.diarization import MockDiarizationProvider

from roomkit_assistant import engine_audio, model_manager, speaker_manager
from roomkit_assistant.engine_audio import setup_diarization
from roomkit_assistant.hooks import _primary_may_speak


class _Enrollable(MockDiarizationProvider):
    """roomkit's mock, with the enrollment calls the engine makes."""

    def __init__(self):
        super().__init__()
        self.cleared = 0
        self.enrolled: list[str] = []

    def clear_speakers(self):
        self.cleared += 1
        self.enrolled.clear()

    def register_speaker(self, name, embeddings):
        assert all(len(sample) == 2 for sample in embeddings)
        self.enrolled.append(name)
        return True

    def extract_embedding(self, pcm, sample_rate):
        return [0.0, 0.0]  # this model's samples hold two values


def _engine(cached):
    notices: list[str] = []
    return SimpleNamespace(
        notices=notices,
        session_notice=SimpleNamespace(emit=notices.append),
        _get_cached=lambda kind, key: cached,
        _set_cached=lambda kind, key, value: None,
        loading_status=SimpleNamespace(emit=lambda _text: None),
        _diarization=None,
        _primary_speaker_mode=False,
        _primary_speaker_name="",
    )


def test_cached_provider_is_reused_with_a_fresh_enrollment(monkeypatch):
    monkeypatch.setattr(model_manager, "is_speaker_model_downloaded", lambda _id: True)
    profile = speaker_manager.SpeakerProfile(name="Alice", embeddings=[[0.1, 0.2]])
    monkeypatch.setattr(speaker_manager, "load_speakers", lambda: [profile])
    cached = _Enrollable()
    cached.enrolled.append("Bob")  # enrolled by the previous session, since deleted
    engine = _engine(cached)
    settings = {"diarization_enabled": True, "diarization_model": "speaker-model"}

    result = setup_diarization(engine, settings, vad_available=True, inference_device="cpu")

    assert result is cached
    assert engine._diarization is cached
    assert cached.cleared == 1
    assert cached.enrolled == ["Alice"]


# -- "Listen only to primary speaker" when nobody can be recognized ------------

_PRIMARY = {
    "diarization_enabled": True,
    "diarization_model": "speaker-model",
    "primary_speaker_mode": True,
}


def _profile(name="Alice", samples=((0.1, 0.2),), primary=True):
    return speaker_manager.SpeakerProfile(
        name=name, embeddings=[list(s) for s in samples], is_primary=primary
    )


@pytest.fixture
def local_model(monkeypatch):
    monkeypatch.setattr(engine_audio, "unavailable_reason", lambda _feature: None)
    monkeypatch.setattr(model_manager, "is_speaker_model_downloaded", lambda _id: True)
    monkeypatch.setattr(speaker_manager, "load_speakers", lambda: [_profile()])


@pytest.mark.parametrize("cause", ["no model", "no vad", "not installed", "not downloaded"])
def test_no_voice_is_let_through_when_identification_cannot_run(local_model, monkeypatch, cause):
    # The session ran without the stage and answered every voice in the room.
    settings = {**_PRIMARY, "diarization_model": "" if cause == "no model" else "speaker-model"}
    if cause == "not installed":
        monkeypatch.setattr(engine_audio, "unavailable_reason", lambda _f: "Install it.")
    if cause == "not downloaded":
        monkeypatch.setattr(model_manager, "is_speaker_model_downloaded", lambda _id: False)
    engine = _engine(_Enrollable())

    result = setup_diarization(
        engine, settings, vad_available=cause != "no vad", inference_device="cpu"
    )

    assert result is None
    assert not _primary_may_speak(engine, SimpleNamespace(speaker=None))
    assert len(engine.notices) == 1 and "answers nobody" in engine.notices[0]


def test_identification_that_cannot_run_only_says_so_without_primary_mode(local_model):
    engine = _engine(_Enrollable())
    settings = {**_PRIMARY, "primary_speaker_mode": False}

    setup_diarization(engine, settings, vad_available=False, inference_device="cpu")

    assert _primary_may_speak(engine, SimpleNamespace(speaker=None))
    assert len(engine.notices) == 1 and "not identified" in engine.notices[0]


def test_primary_mode_means_nothing_while_identification_is_off():
    engine = _engine(None)
    settings = {**_PRIMARY, "diarization_enabled": False}

    setup_diarization(engine, settings, vad_available=True, inference_device="cpu")

    assert _primary_may_speak(engine, SimpleNamespace(speaker=None))
    assert engine.notices == []


@pytest.mark.parametrize(
    "profiles",
    [
        [],
        [_profile("Bob", primary=False)],
        [_profile("Alice", samples=[(0.1, 0.2, 0.3)]), _profile("Bob", primary=False)],
    ],
    ids=["nobody enrolled", "no primary", "primary enrolled with another model"],
)
def test_nobody_is_let_through_without_a_primary_to_recognize(local_model, monkeypatch, profiles):
    monkeypatch.setattr(speaker_manager, "load_speakers", lambda: profiles)
    engine = _engine(_Enrollable())

    setup_diarization(engine, _PRIMARY, vad_available=True, inference_device="cpu")

    assert not _primary_may_speak(engine, SimpleNamespace(speaker="Bob"))
    assert len(engine.notices) == 1 and "answers nobody" in engine.notices[0]


def test_samples_of_another_model_are_left_out(local_model, monkeypatch):
    # sherpa-onnx takes a vector of any size, and compares it all the same.
    mixed = _profile("Alice", samples=[(0.1, 0.2, 0.3), (0.1, 0.2)])
    monkeypatch.setattr(speaker_manager, "load_speakers", lambda: [mixed])
    cached = _Enrollable()
    engine = _engine(cached)

    setup_diarization(engine, _PRIMARY, vad_available=True, inference_device="cpu")

    assert cached.enrolled == ["Alice"]
    assert engine._primary_speaker_name == "Alice"
    assert _primary_may_speak(engine, SimpleNamespace(speaker="Alice"))
    assert engine.notices == []
