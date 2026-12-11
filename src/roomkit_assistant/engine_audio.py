"""Pure-function builders used by the voice engine.

None of these touch the ``Engine`` instance — they build pipeline
providers from a settings dict (or reset state on one).  Keeping them
here lets ``engine.py`` stay focused on session lifecycle.
"""

from __future__ import annotations

import gc
import json
import logging
from typing import Any

from roomkit_assistant.features import unavailable_reason
from roomkit_assistant.paths import data_dir

logger = logging.getLogger(__name__)

# Inbound DSP thread pool: the mic's stage chain (AEC, denoiser, VAD,
# diarization) runs on a roomkit worker thread rather than on the event-loop
# thread — the Qt thread under qasync — so a slow stage no longer stalls the
# UI.  It stayed off while the pool dropped the callbacks the stages fired
# (no audio reached a realtime provider, the VU meter went silent); since
# roomkit 0.95 (RMK-392) every callback goes back to the pipeline's loop, in
# order.  One worker: a desktop runs one session, whose frames stay FIFO.
DSP_THREADS: int | None = 1


# Voice-channel mic rate: what the local VAD, diarization and STT models take.
VC_INPUT_SAMPLE_RATE = 16000


def spare_audio_from_gc() -> None:
    """Keep what is loaded so far out of garbage collection while audio runs.

    A full collection walks every object of the app (some 400 000) holding the
    GIL for 40 to 70 ms.  The microphone's callback waits for it, and the
    system drops what was said meanwhile without a word: the echo canceller is
    then misaligned, and the assistant hears itself and cuts its own reply.
    Nothing is collected here, which would be that same pause; the end of the
    session gives it all back (``gc.unfreeze``).
    """
    gc.freeze()


# ---------------------------------------------------------------------------
# Shared microphone
# ---------------------------------------------------------------------------


def session_input_rate(settings: dict) -> int:
    """The mic rate a session started with *settings* captures at.

    A shared capture source must be opened at this rate to serve the session
    — and replay what was said before it, the wake word's phrase.
    """
    if settings.get("conversation_mode", "realtime") == "voice_channel":
        return VC_INPUT_SAMPLE_RATE
    from roomkit_assistant.realtime_providers import realtime_sample_rate

    return realtime_sample_rate(str(settings.get("provider", "gemini")))


def usable_capture_source(source: Any, sample_rate: int) -> Any:
    """The shared microphone if it can serve a session at *sample_rate*, else None.

    A shared source owns the input format, and refuses a conflicting one
    rather than resampling.  Only hand it over when the rates agree;
    otherwise the session opens its own device and loses the backlog — a
    worse wake-word experience, not a broken session.
    """
    if source is None or source.sample_rate == sample_rate:
        return source
    logger.warning(
        "Shared capture source is %d Hz but this session needs %d Hz — "
        "opening a dedicated device, pre-session audio will be lost",
        source.sample_rate,
        sample_rate,
    )
    return None


# ---------------------------------------------------------------------------
# Telemetry
# ---------------------------------------------------------------------------


def local_audio_backend(**kwargs: Any) -> Any:
    """A LocalAudioBackend that leaves opening its session to the app.

    roomkit's declares ``auto_connect``: attaching its VoiceChannel to a room
    joins a session and starts the mic.  The app opens its own — with the
    wake word's replay mark, and the user's mute applied before the first
    frame — so the automatic one made a second capture, STT stream and
    playback, and every sentence was heard, answered and spoken twice.
    """
    from roomkit.voice.backends import LocalAudioBackend

    class _AppSessionBackend(LocalAudioBackend):
        @property
        def auto_connect(self) -> bool:
            return False

    return _AppSessionBackend(**kwargs)


def build_telemetry(settings: dict | None):
    """The app's kit's telemetry config from settings, or ``None`` for the noop
    default.  The kit lives until the app quits, or until these settings
    change (``engine.kit_config``): its spans leave as the batch exports them.

    Since roomkit 0.112 a span reads an error's class alone and leaves the
    addresses out, unless ``record_sensitive_data`` (Settings → Diagnostics →
    Telemetry, "Include error messages").
    """
    if not settings:
        return None
    provider = settings.get("telemetry_provider", "none")
    if provider == "console":
        from roomkit.telemetry import ConsoleTelemetryProvider

        tracer = ConsoleTelemetryProvider()
    elif provider == "otlp":
        tracer = _build_otlp_telemetry(settings)
    else:
        return None
    if tracer is None:
        return None
    from roomkit.telemetry import TelemetryConfig

    return TelemetryConfig(
        provider=tracer,
        record_sensitive_data=bool(settings.get("telemetry_sensitive_data", False)),
    )


def _build_otlp_telemetry(settings: dict):
    """Build an OpenTelemetryProvider with an OTLP exporter."""
    try:
        from opentelemetry.sdk.resources import Resource  # type: ignore[import-not-found]
        from opentelemetry.sdk.trace import TracerProvider  # type: ignore[import-not-found]
        from opentelemetry.sdk.trace.export import (  # type: ignore[import-not-found]
            BatchSpanProcessor,
        )

        service_name = settings.get("otlp_service_name", "") or "roomkit-assistant"
        resource = Resource.create({"service.name": service_name})
        tracer_provider = TracerProvider(resource=resource)

        endpoint = settings.get("otlp_endpoint", "").strip()
        protocol = settings.get("otlp_protocol", "grpc")

        if protocol == "http":
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (  # type: ignore[import-not-found]
                OTLPSpanExporter,
            )

            exporter = OTLPSpanExporter(endpoint=endpoint or "http://localhost:4318/v1/traces")
        else:
            # Same name, different class than the http branch above — mypy sees
            # the second import as a rebinding, not an alternative.
            from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (  # type: ignore[import-not-found,assignment]
                OTLPSpanExporter,
            )

            exporter = OTLPSpanExporter(endpoint=endpoint or "http://localhost:4317")

        tracer_provider.add_span_processor(BatchSpanProcessor(exporter))

        from roomkit.telemetry import OpenTelemetryProvider

        return OpenTelemetryProvider(tracer_provider=tracer_provider, service_name=service_name)
    except ImportError:
        from roomkit_assistant.features import install_command

        logger.warning(
            "OpenTelemetry packages not installed — falling back to console "
            "telemetry. Install with: %s",
            install_command("telemetry"),
        )
        from roomkit.telemetry import ConsoleTelemetryProvider

        return ConsoleTelemetryProvider()


# ---------------------------------------------------------------------------
# Audio debug / recording
# ---------------------------------------------------------------------------


def build_debug_taps(settings: dict):
    """Build a PipelineDebugTaps from settings, or ``None`` if disabled."""
    if not settings.get("debug_taps_enabled"):
        return None
    from pathlib import Path

    from roomkit.voice.pipeline import PipelineDebugTaps

    output_dir = _output_folder(settings.get("debug_output_dir", ""), "debug_audio")
    stages_str = settings.get("debug_taps_stages", "all")
    stages = [s.strip() for s in stages_str.split(",") if s.strip()]
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    return PipelineDebugTaps(output_dir=output_dir, stages=stages)


def _output_folder(typed: str, default: str) -> str:
    """The folder the user typed, as an absolute path, else *default* in the
    data dir.  roomkit refuses a folder written with ``..`` (0.109: the debug
    taps fail the session's start, the recorder records nothing), and ``~``
    is the user's home, as they meant it."""
    from pathlib import Path

    typed = (typed or "").strip()
    if not typed:
        return str(data_dir() / default)
    return str(Path(typed).expanduser().resolve())


def build_recorder(settings: dict):
    """Build a (WavFileRecorder, RecordingConfig) pair, or (None, None) if disabled.

    The recordings are written unencrypted.  roomkit's file recorders refuse
    to start until the integrator chooses: a ``RecordingEncryption`` cipher, or
    ``storage_encrypted_at_rest`` — the only way it offers to write plain WAV
    files.  This is a debugging aid the user opts into, writing to a folder
    they pick, and its files must stay playable in the Diagnostics page and any
    audio tool; a cipher would make them unreadable there.  The flag records
    that choice, not a claim about the disk — whether the folder sits on an
    encrypted volume is the user's to know, which is why the settings must say
    the files are not encrypted.
    """
    if not settings.get("recording_enabled"):
        return None, None
    from pathlib import Path

    from roomkit.voice.pipeline.recorder import (
        RecordingChannelMode,
        RecordingConfig,
        RecordingMode,
        WavFileRecorder,
    )

    output_dir = _output_folder(settings.get("recording_output_dir", ""), "recordings")
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    config = RecordingConfig(
        mode=RecordingMode(settings.get("recording_mode", "both")),
        channels=RecordingChannelMode(settings.get("recording_channels", "stereo")),
        storage=output_dir,
        storage_encrypted_at_rest=True,
    )
    logger.warning("Session recording on: unencrypted WAV files in %s", output_dir)
    return WavFileRecorder(), config


# ---------------------------------------------------------------------------
# AEC + denoiser
# ---------------------------------------------------------------------------


_AEC_LABELS = {"webrtc": "WebRTC", "1": "WebRTC", "speex": "Speex"}


def build_audio_processing(
    aec_mode: str,
    denoise_mode: str,
    sample_rate: int,
    frame_size: int,
) -> tuple[Any, Any]:
    """Build AEC and denoiser providers. Returns (aec, denoiser).

    An echo canceller that cannot load leaves ``aec`` None rather than failing
    the session: both modes then mute the mic during playback.  Loading fails
    with ImportError when the package is missing, and with OSError when its
    native library is (a frozen bundle without it) or cannot be loaded.
    """
    aec: Any = None
    if aec_mode in ("webrtc", "1"):
        try:
            from roomkit.voice.pipeline.aec import WebRTCAECProvider

            aec = WebRTCAECProvider(sample_rate=sample_rate)
        except (ImportError, OSError):
            logger.warning(
                "WebRTC AEC not available — install aec-audio-processing", exc_info=True
            )
    elif aec_mode == "speex":
        try:
            from roomkit.voice.pipeline.aec import SpeexAECProvider

            aec = SpeexAECProvider(
                frame_size=frame_size,
                filter_length=frame_size * 10,
                sample_rate=sample_rate,
            )
        except (ImportError, OSError):
            logger.warning("Speex AEC not available — install libspeexdsp", exc_info=True)

    denoiser = build_denoiser(denoise_mode, sample_rate)
    return aec, denoiser


def notify_missing_aec(
    aec_mode: str, aec: Any, emit_notice: Any, *, pause_on_playback: bool = True
) -> None:
    """Say in the chat when the selected echo canceller did not load.

    The session still runs, half-duplex: without a canceller the mic is muted
    while the assistant speaks, so the user cannot interrupt it — a change of
    behaviour the user must be able to see, not only a log line.
    """
    label = _AEC_LABELS.get(aec_mode)
    if aec is not None or label is None:
        return
    message = f"{label} echo cancellation could not be loaded (see the log)."
    if pause_on_playback:
        message += (
            " The microphone is muted while the assistant speaks, so it cannot be interrupted."
        )
    emit_notice(message)


# Denoise modes sherpa-onnx runs, by roomkit's model_type: the mode's own name.
_SHERPA_DENOISERS = {"gtcrn": "GTCRN", "dpdfnet": "DPDFNet"}


def notify_missing_denoiser(denoise_mode: str, denoiser: Any, emit_notice: Any) -> None:
    """Say in the chat when GTCRN or DPDFNet is off for want of sherpa-onnx: the
    session runs without noise suppression, and the user chose some."""
    reason = unavailable_reason("local-voice") if denoise_mode in _SHERPA_DENOISERS else None
    if denoiser is None and reason is not None:
        emit_notice(f"No noise suppression this session: {reason}")


def build_denoiser(denoise_mode: str, sample_rate: int) -> Any:
    """Build a denoiser provider for the given mode and sample rate."""
    if denoise_mode == "webrtc":
        try:
            from roomkit.voice.pipeline.denoiser import WebRTCNoiseSuppressorProvider

            return WebRTCNoiseSuppressorProvider(sample_rate=sample_rate)
        except ImportError:
            logger.warning("WebRTC noise suppressor not available")
    elif denoise_mode == "rnnoise":
        try:
            from roomkit.voice.pipeline.denoiser import RNNoiseDenoiserProvider

            return RNNoiseDenoiserProvider(sample_rate=sample_rate)
        except ImportError:
            logger.warning("RNNoise denoiser not available")
    elif denoise_mode in _SHERPA_DENOISERS:
        return _sherpa_denoiser(denoise_mode)
    return None


def _sherpa_denoiser(model_type: str) -> Any:
    """GTCRN or DPDFNet on sherpa-onnx, from the model file the app downloads.

    The file follows from the mode, so the model_type roomkit loads it as
    matches the model.  A file roomkit still refuses (another family, a
    damaged download: a ``ValueError`` since roomkit 0.104, where sherpa-onnx
    ended the process) leaves the session without noise suppression.
    """
    from roomkit_assistant.model_manager import dpdfnet_model_path, gtcrn_model_path

    label = _SHERPA_DENOISERS[model_type]
    reason = unavailable_reason("local-voice")
    if reason is not None:
        # The model runs on sherpa-onnx (notify_missing_denoiser says so).
        logger.warning("%s denoiser off: %s", label, reason)
        return None
    path = dpdfnet_model_path() if model_type == "dpdfnet" else gtcrn_model_path()
    if not path.is_file():
        logger.warning("%s model not downloaded — denoiser disabled", label)
        return None
    from roomkit.voice.pipeline.denoiser import (
        SherpaOnnxDenoiserConfig,
        SherpaOnnxDenoiserProvider,
    )

    try:
        return SherpaOnnxDenoiserProvider(
            SherpaOnnxDenoiserConfig(model_type=model_type, model=str(path))
        )
    except ValueError as exc:
        logger.warning("%s denoiser off: %s", label, exc)
        return None


# ---------------------------------------------------------------------------
# Diarization
# ---------------------------------------------------------------------------


def reset_diarization(diarization: Any) -> None:
    """Forget the enrolled speakers of a cached diarization provider.

    ``clear_speakers()`` drops the enrollment set so a provider reused across
    sessions doesn't carry speakers between conversations; the session then
    enrolls the current profiles again.  The per-stream clustering state needs
    nothing here: ``reset(stream)`` takes a stream id since roomkit keyed that
    state by stream, and the pipeline calls it for the session's stream when
    the session ends.
    """
    diarization.clear_speakers()


def setup_diarization(
    engine: Any,
    settings: dict,
    *,
    vad_available: bool,
    inference_device: str,
) -> Any:
    """Build, cache, and enroll a Voice Channel session's diarization provider.

    Writes these engine attributes as side-effects:

    * ``engine._diarization`` — the provider (or ``None`` when skipped).
    * ``engine._primary_speaker_mode`` — mirror of the user setting.
    * ``engine._primary_speaker_name`` — resolved primary speaker, or ``""``.

    Returns ``None`` when identification is off or cannot run, which the chat
    says.  "Listen only to primary speaker" then holds all the same: with
    nobody to recognize, nobody reaches the assistant and its tools — a
    missing model must not open them to every voice in the room.
    """
    if not settings.get("diarization_enabled"):
        return None
    engine._primary_speaker_mode = bool(settings.get("primary_speaker_mode", False))
    engine._primary_speaker_name = ""
    reason = _diarization_unavailable(settings, vad_available)
    if reason:
        _say_not_identified(engine, reason)
        return None

    from roomkit.voice.pipeline.diarization import SherpaOnnxDiarizationProvider

    from roomkit_assistant.model_manager import build_diarization_config

    model_id = settings["diarization_model"]
    threshold = _coerce_threshold(settings.get("diarization_threshold", 0.4))
    diar_key = ("diar", model_id, inference_device, threshold)
    cached = engine._get_cached("diarization", diar_key)
    if cached is not None:
        diarization = cached
        reset_diarization(diarization)
        logger.info("Diarization: reusing cached %s", model_id)
    else:
        engine.loading_status.emit("Loading speaker model…")
        config = build_diarization_config(model_id, provider=inference_device, threshold=threshold)
        diarization = SherpaOnnxDiarizationProvider(config)
        engine._set_cached("diarization", diar_key, diarization)
    engine._diarization = diarization

    enrolled = _enroll_speakers(diarization)
    if engine._primary_speaker_mode:
        _resolve_primary_speaker(engine, enrolled)

    logger.info(
        "Diarization: model=%s, threshold=%.2f, primary_mode=%s",
        model_id,
        threshold,
        engine._primary_speaker_mode,
    )
    return diarization


def _diarization_unavailable(settings: dict, vad_available: bool) -> str:
    """Why this session cannot recognize a voice, "" when it can."""
    from roomkit_assistant.model_manager import is_speaker_model_downloaded

    model_id = settings.get("diarization_model", "")
    if not model_id:
        return "no speaker model is chosen."
    if not vad_available:
        return "it needs voice detection, which this speech recognition runs without."
    if reason := unavailable_reason("local-voice"):
        return reason  # the speaker model runs on sherpa-onnx
    if not is_speaker_model_downloaded(model_id):
        return "the speaker model is not downloaded."
    return ""


def _say_not_identified(engine: Any, reason: str) -> None:
    logger.warning("Speakers are not identified: %s", reason)
    if engine._primary_speaker_mode:
        _say_nobody_is_heard(engine, reason)
    else:
        engine.session_notice.emit(f"Speakers are not identified this session: {reason}")


def _say_nobody_is_heard(engine: Any, reason: str) -> None:
    """A session that answers no one reads as broken: say what holds it."""
    engine.session_notice.emit(
        "The assistant answers nobody this session. It listens only to the primary speaker, "
        f"who cannot be recognized: {reason} "
        "Change this in Settings → Audio & voice → Speaker recognition."
    )


def _coerce_threshold(raw: Any) -> float:
    """Coerce a settings value to a float, falling back to 0.5 on bad input."""
    if isinstance(raw, str):
        try:
            return float(raw)
        except (ValueError, TypeError):
            return 0.5
    try:
        return float(raw)
    except (ValueError, TypeError):
        return 0.5


def _enroll_speakers(diarization: Any) -> set[str]:
    """Register the enrolled voices; returns the names that can be recognized.

    A sample is a vector only the model that made it can read.  One of another
    size comes from another speaker model, chosen before this one: sherpa-onnx
    takes it without a word and compares it all the same.
    """
    from roomkit_assistant.speaker_manager import load_speakers

    speakers = [speaker for speaker in load_speakers() if speaker.embeddings]
    if not speakers:
        return set()
    size = _embedding_size(diarization)
    enrolled: set[str] = set()
    for speaker in speakers:
        samples = [sample for sample in speaker.embeddings if len(sample) == size]
        ok = bool(samples) and diarization.register_speaker(speaker.name, samples)
        if ok:
            enrolled.add(speaker.name)
        logger.info(
            "Enrolled speaker: %s (%d of %d samples) → %s",
            speaker.name,
            len(samples),
            len(speaker.embeddings),
            ok,
        )
    return enrolled


def _embedding_size(diarization: Any) -> int:
    """How long this model's voice samples are, read off one of silence."""
    rate = 16000
    return len(diarization.extract_embedding(bytes(2 * rate), rate))


def _resolve_primary_speaker(engine: Any, enrolled: set[str]) -> None:
    from roomkit_assistant.speaker_manager import get_primary_speaker

    primary = get_primary_speaker()
    if primary is None:
        _say_nobody_is_heard(engine, "no primary speaker is enrolled.")
    elif primary.name not in enrolled:
        _say_nobody_is_heard(
            engine,
            f"{primary.name} has no voice sample made with this speaker model. Add one.",
        )
    else:
        engine._primary_speaker_name = primary.name


# ---------------------------------------------------------------------------
# Attitude + user-visible error mapping
# ---------------------------------------------------------------------------


def resolve_attitude(settings: dict) -> str:
    """Resolve the selected attitude name to its text content."""
    name = settings.get("selected_attitude", "")
    if not name:
        return ""
    from roomkit_assistant.constants import ATTITUDE_PRESETS

    for pname, ptext in ATTITUDE_PRESETS:
        if pname == name:
            return ptext
    try:
        for att in json.loads(settings.get("custom_attitudes", "[]")):
            if att.get("name") == name:
                return str(att.get("text", ""))
    except (json.JSONDecodeError, TypeError):
        pass
    return ""


def friendly_error(code: str, message: str) -> str:
    """Map raw provider errors to user-friendly messages."""
    low = f"{code} {message}".lower()
    if "1011" in low or "internal error" in low:
        return "Connection lost — the server closed unexpectedly. Try again."
    if "1006" in low or "abnormal" in low:
        return "Connection lost — network interruption."
    if "send_audio_failed" in low:
        return "Audio interrupted — please repeat."
    if "rate_limit" in low or "429" in low:
        return "Rate limited by the provider. Wait a moment and try again."
    if "auth" in low or "401" in low or "403" in low:
        return "Authentication failed — check your API key in Settings."
    return f"{code}: {message}"
