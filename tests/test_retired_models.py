"""A retired default moves on with the default; a deliberate pick stays, and is flagged."""

import pytest
from PySide6.QtCore import QSettings

from roomkit_assistant.engine_vc_helpers import announce_llm_model
from roomkit_assistant.providers import create_ai_provider
from roomkit_assistant.settings import _DEFAULTS, load_settings, save_settings, take_model_notices


def _stored(key: str):
    return QSettings().value(f"room/{key}")


def test_the_default_claude_model_is_sonnet_5_5():
    assert _DEFAULTS["vc_anthropic_model"] == "claude-sonnet-5-5"
    provider = create_ai_provider("anthropic", {"anthropic_api_key": "k"})
    assert provider.model_name == "claude-sonnet-5-5"


def test_the_retired_default_moves_to_its_successor_and_says_so_once():
    save_settings({"vc_anthropic_model": "claude-sonnet-4-5-20250929"})

    assert load_settings()["vc_anthropic_model"] == "claude-sonnet-5-5"
    assert _stored("vc_anthropic_model") == "claude-sonnet-5-5"  # persisted, not per load
    notices = take_model_notices()
    assert len(notices) == 1
    assert "Claude Sonnet 4.5 retires on 2026-11-30" in notices[0]
    assert take_model_notices() == []


def test_a_deliberate_deprecated_pick_is_kept():
    # Claude Sonnet 4 was never the saved default: only the dropdown set it.
    save_settings({"vc_anthropic_model": "claude-sonnet-4-20250514"})

    assert load_settings()["vc_anthropic_model"] == "claude-sonnet-4-20250514"
    assert take_model_notices() == []


def test_a_current_model_is_left_alone():
    save_settings({"vc_anthropic_model": "claude-haiku-4-5-20251001"})

    assert load_settings()["vc_anthropic_model"] == "claude-haiku-4-5-20251001"
    assert take_model_notices() == []


def _announced(model: str) -> list[str]:
    provider = create_ai_provider(
        "anthropic", {"anthropic_api_key": "k", "vc_anthropic_model": model}
    )
    notices: list[str] = []
    announce_llm_model(provider, notices.append)
    return notices


def test_a_session_on_a_deprecated_model_says_it_will_stop_answering():
    notices = _announced("claude-sonnet-4-20250514")

    assert notices == [
        "Claude Sonnet 4 is deprecated by its vendor and will stop answering. "
        "Pick another model in Settings → AI Provider → LLM."
    ]


def test_a_session_on_a_current_model_says_nothing():
    assert _announced("claude-sonnet-5-5") == []


def test_the_migration_notice_reaches_the_next_session_once():
    save_settings({"vc_anthropic_model": "claude-sonnet-4-5-20250929"})
    model = load_settings()["vc_anthropic_model"]

    first = _announced(model)
    assert len(first) == 1 and "Claude Sonnet 5.5" in first[0]
    assert _announced(model) == []


class _NoCatalog:
    def catalog_entry(self):
        raise RuntimeError("no catalog")


def test_a_provider_without_a_catalog_is_not_announced():
    notices: list[str] = []
    announce_llm_model(_NoCatalog(), notices.append)
    assert notices == []


def test_the_shut_down_gemini_default_moves_to_a_catalog_model():
    from roomkit.providers.gemini import GeminiAIProvider

    save_settings({"vc_gemini_model": "gemini-2.0-flash"})

    model = load_settings()["vc_gemini_model"]
    assert model == _DEFAULTS["vc_gemini_model"] == "gemini-3.8-flash"
    assert model in {m.id for m in GeminiAIProvider.available_models() if not m.deprecated}
    assert any("Gemini 2.0 Flash is no longer offered" in n for n in take_model_notices())


def test_the_old_elevenlabs_default_moves_to_v4_and_says_so_once():
    save_settings({"elevenlabs_model": "eleven_v3"})

    assert load_settings()["elevenlabs_model"] == "eleven_v4"
    notices = take_model_notices()
    assert any("ElevenLabs now uses v4" in n for n in notices)
    assert take_model_notices() == []


def test_another_elevenlabs_pick_is_kept():
    save_settings({"elevenlabs_model": "eleven_flash_v2_5"})

    assert load_settings()["elevenlabs_model"] == "eleven_flash_v2_5"


def test_the_old_gpt_live_default_moves_to_1_1_and_says_so_once():
    save_settings({"openai_live_model": "gpt-live-1"})

    assert load_settings()["openai_live_model"] == _DEFAULTS["openai_live_model"] == "gpt-live-1.1"
    notices = take_model_notices()
    assert any("GPT-Live now runs on GPT-Live 1.1" in n for n in notices)
    assert take_model_notices() == []


def test_the_old_gpt_live_backend_moves_to_6_1_terra_and_says_so_once():
    from roomkit.providers.openai import OpenAIAIProvider

    save_settings({"openai_live_backend_model": "gpt-5.6-terra"})

    model = load_settings()["openai_live_backend_model"]
    assert model == _DEFAULTS["openai_live_backend_model"] == "gpt-6.1-terra"
    assert model in {m.id for m in OpenAIAIProvider.available_models() if not m.deprecated}
    assert any("tools model is now GPT-6.1 Terra" in n for n in take_model_notices())
    assert take_model_notices() == []


def test_another_gpt_live_backend_is_kept():
    save_settings({"openai_live_backend_model": "gpt-6-luna"})

    assert load_settings()["openai_live_backend_model"] == "gpt-6-luna"
    assert take_model_notices() == []


def test_the_old_openai_default_moves_to_gpt_6_luna_and_says_so_once():
    from roomkit.providers.openai import OpenAIAIProvider

    save_settings({"vc_openai_model": "gpt-4o"})

    model = load_settings()["vc_openai_model"]
    assert model == _DEFAULTS["vc_openai_model"] == "gpt-6-luna"
    assert model in {m.id for m in OpenAIAIProvider.available_models() if not m.deprecated}
    assert any("GPT-4o is shut down on 2027-01-14" in n for n in take_model_notices())
    assert take_model_notices() == []


@pytest.mark.parametrize("removed", ["piper", "kokoro", "neutts"])
def test_a_removed_local_voice_moves_to_pocket_and_says_so_once(removed):
    from roomkit_assistant.widgets.settings.voice_setup import VC_TTS_PROVIDERS

    save_settings({"vc_tts_provider": removed})

    provider = load_settings()["vc_tts_provider"]
    assert provider == _DEFAULTS["vc_tts_provider"] == "pocket"
    assert provider in {value for _label, value in VC_TTS_PROVIDERS}
    assert _stored("vc_tts_provider") == "pocket"
    notices = take_model_notices()
    assert len(notices) == 1
    assert "Piper, Kokoro and NeuTTS are no longer offered" in notices[0]
    assert take_model_notices() == []


def test_another_tts_pick_is_kept():
    save_settings({"vc_tts_provider": "elevenlabs"})

    assert load_settings()["vc_tts_provider"] == "elevenlabs"
    assert take_model_notices() == []


async def test_a_voice_channel_start_says_it_before_a_provider_can_fail(qapp, monkeypatch):
    # Pocket TTS is not in the `all` extra: a start that cannot build it, or
    # any provider before it, must still say why the voice changed.
    from roomkit_assistant import features
    from roomkit_assistant.engine import Engine

    monkeypatch.setattr(features, "missing_modules", lambda key: ("absent",))
    save_settings({"vc_tts_provider": "piper"})
    load_settings()
    engine = Engine()
    notices: list[str] = []
    engine.session_notice.connect(notices.append)

    await engine._start_voice_channel({"vc_stt_provider": "deepgram"})

    assert len(notices) == 1 and "Piper, Kokoro and NeuTTS are no longer offered" in notices[0]
    assert take_model_notices() == []
