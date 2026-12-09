"""The terms each downloadable model is published under, read at its source.

Shown beside the model before its download and on the About page. A model
added to the library without an entry fails ``tests/test_licenses.py``.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelLicense:
    name: str  # SPDX identifier where there is one
    author: str
    url: str  # where the terms are published
    # What the name alone does not say: shown as a warning before the download.
    condition: str = ""


_HF = "https://huggingface.co"
_GITHUB = "https://github.com"
_KROKO = ModelLicense("CC-BY-SA", "Banafo (Kroko Community)", f"{_HF}/Banafo/Kroko-ASR")
_PIPER = f"{_HF}/rhasspy/piper-voices/blob/main/fr/fr_FR"
_ESPEAK = ModelLicense("GPL-3.0-or-later", "eSpeak NG", f"{_GITHUB}/espeak-ng/espeak-ng")

MODEL_LICENSES: dict[str, ModelLicense] = {
    "whisper-small": ModelLicense("Apache-2.0", "OpenAI", f"{_HF}/openai/whisper-small"),
    "parakeet-offline": ModelLicense("CC-BY-4.0", "NVIDIA", f"{_HF}/nvidia/parakeet-tdt-0.6b-v3"),
    # edge-ai-models hosts the weights of the Community models: samples of its files
    # are found in Kroko-FR and -EN-Community-64-L-Streaming-001.data. Kroko's older
    # .onnx files are other weights, for noncommercial use only.
    "kroko-streaming-fr": _KROKO,
    "kroko-streaming-en": _KROKO,
    "nemotron-streaming": ModelLicense(
        "OpenMDW-1.1", "NVIDIA", f"{_HF}/nvidia/nemotron-3.5-asr-streaming-0.6b"
    ),
    "zipformer-streaming": ModelLicense(
        "Apache-2.0",
        "Shaojie Li",
        f"{_HF}/shaojieli/sherpa-onnx-streaming-zipformer-fr-2023-04-14",
    ),
    "kokoro-int8-multi-lang-v1_0": ModelLicense(
        "Apache-2.0",
        "hexgrad",
        f"{_HF}/hexgrad/Kokoro-82M",
        "Its pronunciation data is eSpeak NG's, under GPL-3.0-or-later.",
    ),
    "tts-weights-vui": ModelLicense("Apache-2.0", "Fluxions, Qwen", f"{_HF}/fluxions/vui"),
    "tts-weights-vui-cloning": ModelLicense(
        "Apache-2.0", "Qwen", f"{_HF}/Qwen/Qwen3-TTS-12Hz-0.6B-Base"
    ),
    "tts-weights-pocket": ModelLicense("CC-BY-4.0", "Kyutai", f"{_HF}/kyutai/pocket-tts"),
    "espeak-ng-data": _ESPEAK,
    "piper-siwis-medium": ModelLicense(
        "CC-BY-4.0", "Piper, SIWIS dataset", f"{_PIPER}/siwis/medium/MODEL_CARD"
    ),
    "piper-mls-medium": ModelLicense(
        "CC-BY-4.0", "Piper, Multilingual LibriSpeech", f"{_PIPER}/mls/medium/MODEL_CARD"
    ),
    "piper-tom-medium": ModelLicense(
        "AGPL-3.0",
        "Piper, Tjiho",
        f"{_PIPER}/tom/medium/MODEL_CARD",
        "Sharing it, or a service that uses it, means sharing the source under the same license.",
    ),
    "ten-vad": ModelLicense(
        "Apache-2.0 with conditions",
        "TEN Framework, Agora",
        f"{_GITHUB}/TEN-framework/ten-vad/blob/main/LICENSE",
        "It may not be used to compete with Agora's offerings.",
    ),
    "silero-vad": ModelLicense("MIT", "Silero Team", f"{_GITHUB}/snakers4/silero-vad"),
    "gtcrn-denoiser": ModelLicense("MIT", "Xiaobin Rong", f"{_GITHUB}/Xiaobin-Rong/gtcrn"),
    "dpdfnet2-denoiser": ModelLicense("Apache-2.0", "Ceva", f"{_GITHUB}/ceva-ip/DPDFNet"),
    "smart-turn-v3": ModelLicense(
        "BSD-2-Clause", "Daily (Pipecat)", f"{_HF}/pipecat-ai/smart-turn-v3"
    ),
    "nemo-titanet-large": ModelLicense(
        "CC-BY-4.0", "NVIDIA", f"{_HF}/nvidia/speakerverification_en_titanet_large"
    ),
    "wespeaker-resnet34-lm": ModelLicense(
        "CC-BY-4.0",
        "WeSpeaker, VoxCeleb dataset",
        f"{_GITHUB}/wenet-e2e/wespeaker/blob/master/docs/pretrained.md",
    ),
    "3dspeaker-campplus-voxceleb": ModelLicense(
        "Apache-2.0", "3D-Speaker", f"{_GITHUB}/modelscope/3D-Speaker"
    ),
    # Published before Kroko's Community models: the terms of its page at that date.
    "wakeword-kroko-fr": ModelLicense(
        "Noncommercial use",
        "Banafo (Kroko)",
        f"{_HF}/Banafo/Kroko-ASR/blob/c683ee760ec77c86ab49dd9bf524e72ef1a47b3d/README.md",
        "Free for noncommercial use only. Commercial use needs a license from Banafo.",
    ),
}
