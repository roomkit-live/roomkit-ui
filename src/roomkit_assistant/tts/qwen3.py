"""Qwen3-TTS provider factory."""

from __future__ import annotations

from typing import Any

from roomkit_assistant.session_models import built_with
from roomkit_assistant.tts._util import require_ref_audio


def create(settings: dict) -> tuple[Any, int]:
    """Create a Qwen3-TTS provider from settings. Returns (provider, 24000)."""
    from roomkit.voice.tts import Qwen3TTSConfig, Qwen3TTSProvider, Qwen3VoiceCloneConfig

    ref_audio, ref_text = require_ref_audio(settings, "Qwen3-TTS")
    config = Qwen3TTSConfig(
        voices={"default": Qwen3VoiceCloneConfig(ref_audio=ref_audio, ref_text=ref_text)},
    )
    return built_with(Qwen3TTSProvider(config), config), 24000
