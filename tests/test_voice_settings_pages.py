"""Voice settings retain choices, explain prerequisites and share download lifetime."""

import asyncio
from types import SimpleNamespace

import pytest
import shiboken6
from PySide6.QtWidgets import QComboBox

from roomkit_assistant import model_catalog, model_manager
from roomkit_assistant.settings import load_settings, save_settings
from roomkit_assistant.theme_live import apply_theme
from roomkit_assistant.wakeword import phrase as wake_phrase
from roomkit_assistant.widgets.settings import wakeword_page
from roomkit_assistant.widgets.settings.dictation_page import _DictationPage
from roomkit_assistant.widgets.settings.model_jobs import ModelDownloads
from roomkit_assistant.widgets.settings.model_library import wakeword_model
from roomkit_assistant.widgets.settings.models_page import _ModelsPage
from roomkit_assistant.widgets.settings.panel import SettingsPanel


@pytest.fixture
def world(qapp, monkeypatch, tmp_path):
    state = SimpleNamespace(backend=None)
    monkeypatch.setattr(model_catalog, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(wake_phrase, "unavailable_reason", lambda _: state.backend)
    runner = ModelDownloads(qapp)
    monkeypatch.setattr(qapp, "_roomkit_model_downloads", runner, raising=False)
    state.runner = runner
    state.widgets = []

    def open_widget(widget_type, *args):
        widget = widget_type(*args)
        state.widgets.append(widget)
        return widget

    state.open = open_widget
    yield state
    for widget in state.widgets:
        if shiboken6.isValid(widget):
            shiboken6.delete(widget)
    shiboken6.delete(runner)


def _model_exists():
    folder = model_catalog.wakeword_model_path()
    folder.mkdir(parents=True, exist_ok=True)
    for name in model_catalog._WAKEWORD_FILES:
        (folder / name).write_bytes(b"test-model")


async def _until(condition):
    for _ in range(500):
        if condition():
            return
        await asyncio.sleep(0.01)
    assert condition(), "Background work did not reach the expected state"


def test_dictation_preserves_a_missing_model_and_does_not_replace_it_on_refresh(
    world, monkeypatch
):
    available = {"parakeet-offline"}
    monkeypatch.setattr(model_manager, "is_model_downloaded", lambda key: key in available)
    page = world.open(_DictationPage, {"stt_provider": "local", "stt_model": "whisper-small"})
    assert page.selected_model_id() == "whisper-small"
    assert "not downloaded" in page._model_combo.currentText()
    assert not page._no_models_hint.isHidden()
    available.add("whisper-small")
    page.refresh_model_combo()
    assert page.selected_model_id() == "whisper-small"
    assert "not downloaded" not in page._model_combo.currentText()
    assert page._no_models_hint.isHidden()
    page._model_combo.setCurrentIndex(page._model_combo.findData("parakeet-offline"))
    available.clear()
    page.refresh_model_combo()
    assert page.get_settings()["stt_model"] == "parakeet-offline"


def test_disabling_or_switching_dictation_keeps_its_choices(world, monkeypatch):
    monkeypatch.setattr(model_manager, "is_model_downloaded", lambda key: key == "whisper-small")
    settings = {
        "stt_enabled": True,
        "stt_provider": "local",
        "stt_model": "whisper-small",
        "stt_translate": True,
        "stt_hotkey": "<ctrl>+<shift>+d",
        "dictation_language": "de",
    }
    page = world.open(_DictationPage, settings)
    for index in (0, 1, 2):
        page.stt_provider.setCurrentIndex(index)
        assert page.translate.isChecked()
        assert page._translation_row.isHidden() == (index != 2)
    page.enabled.setChecked(False)
    assert not page.hotkey.isEnabled()
    assert page.get_settings() == {**settings, "stt_enabled": False}


@pytest.mark.parametrize("blocked", ["backend", "model", "phrase"])
def test_wakeword_refresh_preserves_intent_when_a_prerequisite_is_missing(world, blocked):
    if blocked != "model":
        _model_exists()
    if blocked == "backend":
        world.backend = "Install the wakeword component"
    settings = {
        "wakeword_enabled": True,
        "wakeword_phrases": "" if blocked == "phrase" else "salut marcel",
        "wakeword_sensitivity": "responsive",
        "idle_hangup_enabled": False,
        "idle_hangup_seconds": 35,
    }
    page = world.open(wakeword_page._WakeWordPage, settings)
    page.refresh()
    assert page.get_settings() == settings
    assert page._enabled.isEnabled()  # A blocked feature can still be switched off.
    page._enabled.setChecked(False)
    assert not page._enabled.isEnabled()
    assert page.get_settings()["wakeword_enabled"] is False
    assert not page._hangup_seconds.isEnabled()
    page._hangup_enabled.setChecked(True)
    assert page._hangup_seconds.isEnabled()
    assert page._hangup_seconds.value() == 35


def test_a_phrase_is_checked_as_it_is_typed(world):
    _model_exists()
    page = world.open(wakeword_page._WakeWordPage, {})
    assert page._status.text() == "Type a wake phrase."
    assert page._status.property("tone") == "neutral"  # nothing typed is no mistake
    assert not page._enabled.isEnabled()
    page._phrases.setText("ok")
    assert "too short" in page._status.text()
    assert page._status.property("tone") == "error"
    assert not page._enabled.isEnabled()
    page._phrases.setText("  Salut   Marcel ")
    assert page._status.property("tone") == "success"
    assert page._enabled.isEnabled()
    assert page.get_settings()["wakeword_phrases"] == "Salut Marcel"


def test_several_phrases_are_typed_with_commas_and_the_wrong_one_is_named(world):
    _model_exists()
    page = world.open(wakeword_page._WakeWordPage, {})
    page._phrases.setText("Hey Nova, ")  # about to type the next one
    assert page._status.property("tone") == "success"
    page._phrases.setText("Hey Nova, ok")
    assert "'ok' is too short" in page._status.text()
    page._phrases.setText(" Hey  Nova ,OK Nova,")
    assert page._status.property("tone") == "success"
    assert page.get_settings()["wakeword_phrases"] == "Hey Nova, OK Nova"


def test_the_model_s_terms_are_shown_before_its_download(world):
    page = world.open(wakeword_page._WakeWordPage, {})
    assert page._model_row.phase == "available"
    assert "noncommercial use only" in page._model_row.terms.condition.text()


async def test_wakeword_and_library_share_download_progress_across_closure(
    world, monkeypatch, qapp
):
    gate = asyncio.Event()
    calls = []

    async def download(progress):
        calls.append(True)
        progress(42, 100)
        await gate.wait()
        _model_exists()

    monkeypatch.setattr(model_manager, "download_wakeword_model", download)
    page = world.open(wakeword_page._WakeWordPage, {})
    page._model_row.action_btn.click()
    await _until(lambda: page._model_row.phase == "downloading")
    shiboken6.delete(page)
    library = world.open(_ModelsPage, {})
    row = library.rows[model_catalog.WAKEWORD_MODEL_ID]
    assert row.progress_bar.value() == 42
    world.runner.start(row.model)
    reopened = world.open(wakeword_page._WakeWordPage, {"wakeword_phrases": "salut marcel"})
    assert reopened._model_row.progress_bar.value() == 42
    assert "downloading" in reopened._status.text()
    for theme in ("light", "dark"):
        apply_theme(theme)
        qapp.processEvents()
        assert reopened._model_row.progress_bar.value() == 42
    gate.set()
    await _until(lambda: not world.runner._tasks)
    assert len(calls) == 1
    assert row.phase == reopened._model_row.phase == "downloaded"
    assert reopened._enabled.isEnabled()


async def test_download_failure_survives_reopening_and_can_be_retried(world, monkeypatch):
    attempts = []

    async def download(progress):
        attempts.append(True)
        if len(attempts) == 1:
            raise RuntimeError("Checksum mismatch")
        _model_exists()

    monkeypatch.setattr(model_manager, "download_wakeword_model", download)
    page = world.open(wakeword_page._WakeWordPage, {})
    page._model_row.action_btn.click()
    await _until(lambda: not world.runner._tasks)
    shiboken6.delete(page)
    reopened = world.open(wakeword_page._WakeWordPage, {"wakeword_phrases": "salut marcel"})
    assert "Checksum mismatch" in reopened._model_row.error.text()
    assert reopened._model_row.action_btn.text() == "Retry download"
    reopened._model_row.action_btn.click()
    await _until(lambda: not world.runner._tasks)
    assert len(attempts) == 2
    assert reopened._enabled.isEnabled()
    assert not reopened._model_row.error.text()


def test_the_wakeword_model_is_deleted_whole(world):
    _model_exists()
    wakeword_model().delete()
    assert not (model_catalog.get_models_dir() / model_catalog.WAKEWORD_MODEL_ID).exists()


@pytest.mark.parametrize(
    ("query", "page_key", "field"),
    [
        ("Dictation shortcut", "dictation", "enabled"),
        ("Dictation local model", "dictation", "stt_provider"),
        ("Translate dictation to English", "dictation", "stt_provider"),
        ("Listen for the wake word", "wakeword", "_phrases"),
        ("Quiet period", "wakeword", "_hangup_enabled"),
    ],
)
def test_search_explains_prerequisites_without_enabling_them(world, qapp, query, page_key, field):
    save_settings({"stt_enabled": False, "stt_provider": "openai", "idle_hangup_enabled": False})
    panel = world.open(SettingsPanel)
    before = {**panel.page("dictation").get_settings(), **panel.page("wakeword").get_settings()}
    panel.show()
    panel.activateWindow()
    panel._search.setText(query)
    panel._search_results.activate_current()
    qapp.processEvents()
    page = panel.page(page_key)
    assert panel._resolve(page, field).hasFocus()
    assert {
        **panel.page("dictation").get_settings(),
        **panel.page("wakeword").get_settings(),
    } == before
    assert not panel._search_notice.text().startswith("Found:")


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("page_key", ["dictation", "wakeword"])
def test_voice_pages_fit_at_minimum_width_and_keep_edits_through_theme_changes(
    world, qapp, theme, page_key
):
    save_settings({"stt_provider": "local", "stt_model": "whisper-small"})
    panel = world.open(SettingsPanel)
    panel.show()
    panel.resize(panel.minimumSize())
    panel._sidebar.select_page(page_key)
    page = panel.page(page_key)
    before = page.get_settings()
    apply_theme(theme)
    qapp.processEvents()
    panel.grab()
    assert panel._scrolls[page_key].horizontalScrollBar().maximum() == 0
    assert page.get_settings() == before
    for field in page.findChildren(QComboBox):
        if field.isVisible():
            assert field.height() >= field.minimumSizeHint().height()
    panel.reject()
    saved = load_settings()
    for key, value in before.items():
        assert saved[key] == value
