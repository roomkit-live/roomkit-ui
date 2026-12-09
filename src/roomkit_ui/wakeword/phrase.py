"""The typed wake phrase: whether it can be listened for, and what recognizes it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from roomkit_ui.features import unavailable_reason
from roomkit_ui.model_catalog import is_wakeword_model_downloaded, wakeword_model_path

if TYPE_CHECKING:
    from roomkit.voice import WakeWordDetector

# How far from the phrase speech may sound (SherpaOnnxWakeWordConfig).  Measured on
# 11 phrases, 264 synthetic recordings of them and 264 of near phrases: heard
# 222, 232 and 240 times; woken by a near phrase 5, 9 and 40 times (76 at 0.2).
MAX_DISTANCE = {"cautious": 0.0625, "balanced": 0.125, "responsive": 0.16}


def phrase_error(phrase: str) -> str | None:
    """Why *phrase* cannot be a wake phrase, or None. Loads no model."""
    from roomkit.voice import SherpaOnnxWakeWordDetector

    if not phrase.strip():
        return "Type a wake phrase."
    try:
        SherpaOnnxWakeWordDetector.validate_phrase(phrase)
    except ValueError as exc:
        reason = str(exc)
        return f"{reason[:1].upper()}{reason[1:]}."
    return None


def not_ready_reason(phrase: str) -> str | None:
    """What is missing to listen for *phrase* on this computer, or None."""
    if reason := phrase_error(phrase) or unavailable_reason("wakeword"):
        return reason
    if not is_wakeword_model_downloaded():
        return "Download the wake word model."
    return None


def load_detector(phrase: str, sensitivity: str) -> WakeWordDetector:
    """The recognizer listening for *phrase*. Blocking: it loads the model."""
    from roomkit.voice import SherpaOnnxWakeWordConfig, SherpaOnnxWakeWordDetector

    config = SherpaOnnxWakeWordConfig(
        max_distance=MAX_DISTANCE.get(sensitivity, MAX_DISTANCE["balanced"])
    )
    return SherpaOnnxWakeWordDetector.kroko_fr([phrase], config, directory=wakeword_model_path())
