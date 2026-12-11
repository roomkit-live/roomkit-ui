"""Voice-Channel (STT → LLM → TTS) session mixin for ``Engine``.

Owns the classical voice pipeline: a ``VoiceChannel`` wired to a
``LocalAudioBackend``, plus an ``AIChannel`` for the LLM turn.  Covers
local / Gradium / Deepgram STT, cloud-or-local AI providers, cached
TTS, VAD + diarization + smart-turn, skills, and MCP tools.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import UTC, datetime
from typing import Any

from roomkit_assistant.agent_hooks import register_agent_hooks
from roomkit_assistant.audio_tags import audio_tags_note
from roomkit_assistant.call_mode import build_call_backend, call_notice
from roomkit_assistant.engine_audio import (
    DSP_THREADS,
    VC_INPUT_SAMPLE_RATE,
    build_audio_processing,
    build_debug_taps,
    build_recorder,
    local_audio_backend,
    notify_missing_aec,
    notify_missing_denoiser,
    setup_diarization,
    spare_audio_from_gc,
    usable_capture_source,
)
from roomkit_assistant.engine_state import EngineState
from roomkit_assistant.engine_vc_helpers import (
    LOCAL_LLMS,
    announce_llm_model,
    build_interruption,
    build_tts_filter,
    build_turn_detector,
    local_window,
    log_vc_audio_pipeline,
    mcp_servers_configured,
    reasoning_options,
    register_local_tool_hint,
    smart_turn_config,
    start_local_llm,
    tts_context,
    turn_incomplete_wait_ms,
    warm_up,
)
from roomkit_assistant.features import (
    STT_PROVIDER_FEATURES,
    FeatureUnavailableError,
    require,
    unavailable_reason,
)
from roomkit_assistant.hooks import register_tool_intents, register_vc_hooks
from roomkit_assistant.memory import session_window
from roomkit_assistant.missing_key import MissingKeyError
from roomkit_assistant.providers import create_ai_provider, llm_settings
from roomkit_assistant.session_ending import session_ending
from roomkit_assistant.session_models import built_with, voice_channel_models
from roomkit_assistant.speaker_naming import (
    NAME_SPEAKER_TOOL,
    build_roster,
    start_notices,
    with_speaker_note,
)
from roomkit_assistant.tool_catalog import disabled_tools
from roomkit_assistant.toolset import ToolSet, tool_search_options
from roomkit_assistant.tts import (
    create_tts_provider,
    is_cached_tts,
    tts_cache_fields,
    tts_prompt_note,
)
from roomkit_assistant.vc_agent import BACKGROUND_WORKER, build_vc_agent, warm_up_worker
from roomkit_assistant.vc_stt import CLOUD_STT_BUILDERS, build_turn_vad, stt_needs_turn_vad

logger = logging.getLogger(__name__)

_BLOCK_MS = 20


class VoiceChannelMixin:
    """STT → LLM → TTS session setup for ``Engine``.

    Attribute annotations mirror the concrete ``Engine`` so mypy can type
    ``self._attitude`` and friends from inside mixin methods.
    """

    _state: EngineState
    _attitude: str
    _attitude_name: str
    _base_system_prompt: str
    _room_id: str
    _memory_recap: str
    _stt: Any
    _tts: Any
    _backend: Any
    _channel: Any
    _ai_channel: Any
    _kit: Any
    _session: Any
    _mcp: Any
    _skill_approvals: Any
    _diarization: Any
    _primary_speaker_mode: bool
    _primary_speaker_name: str
    _ai_pricing: Any
    _task_pricing: Any
    _images_priced: bool
    _usage_cost: float
    _usage_in: int
    _usage_out: int
    _pending_tool_calls: int
    _capture_source: Any
    _capture_since: Any
    _vc_agent: Any
    _speakers: Any

    def _accumulate_usage(self, usage: dict, *, task: bool = False) -> None:
        """Add one AI response's token usage to the session totals and emit.

        Called from the ON_AI_RESPONSE hook.  Cost is priced with the model
        that answered's catalog ``ModelPricing`` when roomkit carries one: the
        session LLM's, or with *task* the background tasks' model of its own.
        Without one (local models, unknown ids) only token counts are reported.
        """
        pricing = self._task_pricing if task else self._ai_pricing
        self._usage_in += (
            _usage_int(usage, "input_tokens")
            + _usage_int(usage, "cache_read_input_tokens")
            + _usage_int(usage, "cache_creation_input_tokens")
        )
        self._usage_out += _usage_int(usage, "output_tokens")
        if pricing is not None:
            try:
                self._usage_cost += pricing.cost_for(usage)
            except Exception:
                logger.debug("cost_for() failed for usage=%s", usage, exc_info=True)
        self._emit_usage()

    def _add_image_cost(self, usage: dict, pricing: Any) -> None:
        """Add a drawing's cost: priced by its image model's catalog entry, or
        the amount the vendor reports it billed (``usage["cost"]``).  Its
        tokens are the image model's, kept out of the conversation's counts.
        A model billed per image with no price in roomkit adds nothing."""
        cost: float | None = None
        if pricing is not None:
            try:
                cost = pricing.cost_for(usage)
            except Exception:
                logger.debug("cost_for() failed for image usage=%s", usage, exc_info=True)
        elif isinstance(usage.get("cost"), int | float):
            cost = float(usage["cost"])
        if cost is None:
            return
        self._usage_cost += cost
        self._images_priced = True
        self._emit_usage()

    def _emit_usage(self) -> None:
        priced = (
            self._ai_pricing is not None or self._task_pricing is not None or self._images_priced
        )
        payload = {
            "cost_usd": self._usage_cost if priced else None,
            "input_tokens": self._usage_in,
            "output_tokens": self._usage_out,
        }
        try:
            self.session_cost.emit(payload)  # type: ignore[attr-defined]
        except Exception:
            pass

    async def _start_voice_channel(self, settings: dict) -> None:
        from roomkit_assistant.settings import take_model_notices

        try:
            voice_note = _voice_note(settings)
            system_prompt = self._compose_session_prompt(  # type: ignore[attr-defined]
                settings, voice_note=voice_note
            )
            inference_device = settings.get("inference_device", "cpu")
            aec_mode = settings.get("aec_mode", "webrtc")
            if self._find_call(settings):  # type: ignore[attr-defined]
                # Before the providers are built; the voice never reaches the
                # speakers, so there is no echo to cancel.
                aec_mode = "none"
            denoise_mode = settings.get("denoise", "none")
            # A saved choice moved on (settings._RETIRED_DEFAULTS): said before the
            # providers are built, so a TTS this install lacks does not hide why.
            for notice in take_model_notices():
                self.session_notice.emit(notice)  # type: ignore[attr-defined]

            # 1-2. STT + TTS providers
            stt, stt_provider_name = await self._build_stt(settings, inference_device)
            self._stt = stt
            self._speakers = build_roster(settings)
            self._announce_speakers()
            tts, output_sample_rate = await self._build_tts(settings, inference_device)
            self._tts = tts  # type: ignore[attr-defined]

            # 3. LLM provider
            self.loading_status.emit("Connecting to LLM…")  # type: ignore[attr-defined]
            llm_provider_name = settings.get("vc_llm_provider", "anthropic")
            ai_provider = create_ai_provider(llm_provider_name, settings)
            self._ai_provider = ai_provider  # type: ignore[attr-defined]
            self._live_images_reason = (  # type: ignore[attr-defined]
                ""
                if getattr(ai_provider, "supports_vision", False)
                else "The conversation model does not see images (Think · LLM)."
            )
            model = ai_provider.model_name
            self._ai_pricing = _model_pricing(ai_provider)  # type: ignore[attr-defined]
            announce_llm_model(ai_provider, self.session_notice.emit)  # type: ignore[attr-defined]
            await start_local_llm(ai_provider, self.loading_status.emit)  # type: ignore[attr-defined]

            # 4-5. Audio backend
            input_sample_rate = VC_INPUT_SAMPLE_RATE
            frame_size = input_sample_rate * _BLOCK_MS // 1000
            aec, denoiser = build_audio_processing(
                aec_mode, denoise_mode, input_sample_rate, frame_size
            )
            notify_missing_aec(aec_mode, aec, self.session_notice.emit)  # type: ignore[attr-defined]
            notify_missing_denoiser(denoise_mode, denoiser, self.session_notice.emit)  # type: ignore[attr-defined]
            backend = self._build_vc_backend(settings, aec, output_sample_rate)
            self._backend = backend  # type: ignore[attr-defined]
            if self._call_apps:
                self.session_notice.emit(  # type: ignore[attr-defined]
                    call_notice(
                        self._call_apps,
                        transcription_only=settings.get("vc_call_transcription_only", False),
                    )
                )
            log_vc_audio_pipeline(aec, denoiser, input_sample_rate, output_sample_rate)

            # 6. VAD, diarization, interruption, turn detector → the pipeline
            pipeline = await self._build_vc_pipeline(
                settings, stt, stt_provider_name, inference_device, aec, denoiser
            )

            # 7. VoiceChannel
            tts_filter = build_tts_filter(settings)
            ending = session_ending(settings, by_wake_word=self._capture_since is not None)
            voice = _build_voice_channel(stt, tts, backend, pipeline, tts_filter, ending)
            self._channel = voice  # type: ignore[attr-defined]

            # 8-9. Skills, tools, then the AIChannel that takes their options
            ai_channel, tools, skills_registry = await self._build_vc_ai_channel(
                settings, ai_provider, llm_provider_name, system_prompt
            )
            self._ai_channel = ai_channel  # type: ignore[attr-defined]

            # 10-11. Framework + hooks
            voice_binding = await self._open_vc_room(
                settings, voice, ai_channel, tts_filter, llm_provider_name
            )

            # 12. Connect and start
            self.loading_status.emit("Starting voice channel…")  # type: ignore[attr-defined]
            await self._listen(backend, voice, voice_binding)

            self._spk_rms_queue.clear()  # type: ignore[attr-defined]
            self._spk_timer.start()  # type: ignore[attr-defined]
            self._pending_tool_calls = 0  # type: ignore[attr-defined]
            self._watchdog.start()  # type: ignore[attr-defined]

            self._enter_active()  # type: ignore[attr-defined]

            self._emit_session_info(  # type: ignore[attr-defined]
                provider=llm_provider_name,
                model=model,
                tools=tools,
                skills_registry=skills_registry,
                mode="voice_channel",
                models=voice_channel_models(
                    settings,
                    stt=stt,
                    stt_provider=stt_provider_name,
                    llm=ai_provider,
                    tts=tts,
                    agent=self._vc_agent,
                ),
                agent=self._vc_agent.summary,
            )

        except FeatureUnavailableError as e:
            # Not a fault: the backend is not installed, and the chat says how.
            logger.warning("Session not started: %s", e)
            await self._fail_start(str(e), missing=e.feature)  # type: ignore[attr-defined]
        except MissingKeyError as e:
            # Nor is a provider chosen before its key was entered.
            logger.warning("Session not started: %s", e)
            await self._fail_start(str(e), key_missing=True)  # type: ignore[attr-defined]
        except Exception as e:
            logger.exception("Failed to start voice channel session")
            await self._fail_start(str(e))  # type: ignore[attr-defined]

    async def _build_vc_pipeline(
        self,
        settings: dict,
        stt: Any,
        stt_provider_name: str,
        inference_device: str,
        aec: Any,
        denoiser: Any,
    ) -> Any:
        """The session's AudioPipelineConfig: VAD (local or turnless STT),
        diarization, barge-in, turn detector, debug taps and recording."""
        from roomkit.voice.pipeline import AudioPipelineConfig

        vad = self._build_vc_vad(settings, stt_provider_name, inference_device)
        # An STT that tells the voices apart (Muse) replaces the local stage.
        diarization = None
        if self._speakers is None:
            diarization = setup_diarization(
                self,
                settings,
                vad_available=vad is not None,
                inference_device=inference_device,
            )
        interruption = build_interruption(
            settings, stt_streams=bool(getattr(stt, "supports_streaming", False))
        )
        turn_detector = await self._build_turn_detector(settings, inference_device)
        recorder, recording_config = build_recorder(settings)
        return AudioPipelineConfig(
            aec=aec,
            denoiser=denoiser,
            vad=vad,
            interruption=interruption,
            diarization=diarization,
            turn_detector=turn_detector,
            turn_incomplete_wait_ms=turn_incomplete_wait_ms(settings),
            debug_taps=build_debug_taps(settings),
            recorder=recorder,
            recording_config=recording_config,
            inbound_dsp_threads=DSP_THREADS,
        )

    async def _build_vc_ai_channel(
        self, settings: dict, ai_provider: Any, llm_provider_name: str, system_prompt: str
    ) -> tuple[Any, list[dict], Any]:
        """The AIChannel, after the skills, tools and agent parts it is built with.

        Returns ``(ai_channel, tools, skills_registry)``.
        """
        from roomkit.channels import AIChannel

        toolset, skills_registry = await self._load_vc_tools(settings, llm_provider_name)
        self._vc_agent = build_vc_agent(
            settings,
            ai_provider,
            self.session_notice.emit,  # type: ignore[attr-defined]
            tools=bool(toolset.all),
        )

        reasoning = reasoning_options(settings, llm_provider_name)
        logger.info("LLM reasoning: %s", reasoning or "model default")
        ai_channel = AIChannel(
            "ai",
            provider=ai_provider,
            system_prompt=system_prompt,
            # Earlier Live calls in this room reach the model through the
            # resume context; the rolling window contains this call only.
            memory=session_window(datetime.now(UTC), context_window=local_window(ai_provider)),
            tool_handler=self._handle_tool_call,  # type: ignore[attr-defined]
            config_provider=self._conversation_turn_config(toolset),
            skills=skills_registry,
            retry_policy=_turn_retry_policy(),
            # The sentence the chat shows for each call (ToolCall.intent).
            tool_call_intents=True,
            **reasoning,
            **toolset.channel_options(),
            **tool_search_options(
                settings, realtime=False, local_model=llm_provider_name in LOCAL_LLMS
            ),
            **self._vc_agent.channel_options(),
        )
        if self._vc_agent.worker is not None:
            self._task_pricing = _model_pricing(self._vc_agent.worker)
            self._vc_agent.worker_channel = _background_worker_channel(
                settings, self._vc_agent, system_prompt, toolset, skills_registry, self
            )
            # Not awaited: the session opens while the tasks' model loads.
            self._create_owned_task(  # type: ignore[attr-defined]
                warm_up_worker(self._vc_agent.worker, self.session_notice.emit),  # type: ignore[attr-defined]
                name="background-model",
            )
        return ai_channel, toolset.all, skills_registry

    def _conversation_turn_config(self, toolset: ToolSet) -> Any:
        """Tools and any speaker and desktop notes for a text or Voice Channel turn."""
        provide = toolset.turn_config()
        if self._speakers is not None:
            provide = with_speaker_note(provide, self)
        if self._desktop_context is not None:
            provide = self._desktop_context.turn_config(provide, self)
        return provide

    def _announce_speakers(self) -> None:
        """Say in the chat what primary-speaker mode holds back until a
        voice is known to be the user's (start_notices)."""
        if self._speakers is None:
            return
        for notice in start_notices(self._speakers):
            self.session_notice.emit(notice)  # type: ignore[attr-defined]

    async def _load_vc_tools(self, settings: dict, llm_provider_name: str) -> tuple[ToolSet, Any]:
        """The session's tools and skills: none for a local model with
        "supports tool use" off.  Returns ``(toolset, skills_registry)``."""
        if llm_provider_name == "local" and not settings.get("vc_local_tools", True):
            logger.info("Local model tool support disabled — skipping MCP/tools")
            return ToolSet(builtin=[], cli=[], mcp=[]), None
        if mcp_servers_configured(settings):
            self.loading_status.emit("Connecting MCP servers…")  # type: ignore[attr-defined]
        session_builtins = []
        if self._speakers is not None and "name_speaker" not in disabled_tools(settings):
            # The assistant names the voices it hears introduced, unless the
            # user turned the tool off (Integrations → Tools).
            session_builtins.append(NAME_SPEAKER_TOOL)
            self._speakers.assistant_names = True
        toolset = await self._setup_tools(  # type: ignore[attr-defined]
            settings, session_builtins=session_builtins
        )
        return toolset, await self._load_all_skills(settings, toolset)

    async def _open_vc_room(
        self,
        settings: dict,
        voice: Any,
        ai_channel: Any,
        tts_filter: Any,
        llm_provider_name: str,
    ) -> Any:
        """Put both channels on the app's kit, attach them to the durable
        room, register the hooks: all of it the session's, taken off at its
        end (``session_kit``).  Returns the voice channel's binding."""
        from roomkit import RoomKit
        from roomkit.models import ChannelCategory

        from roomkit_assistant.memory import ensure_room, memory_recap

        session, store = await self._attach_session(RoomKit, settings)  # type: ignore[attr-defined]
        kit = session.kit
        session.register_channel(voice)
        session.register_channel(ai_channel)
        # The agent itself does the work, or its worker, in a room of its
        # own, with the session's tools (ToolSet.turn_config); its result
        # comes back as a turn the agent speaks.
        self._vc_agent.setup_background(session, ai_channel)
        if llm_provider_name != "local" or settings.get("vc_local_tools", True):
            session.setup_acp(ai_channel, self._room_id)
        await ensure_room(kit, self._room_id, channels=("voice", "ai"))
        if store is not None and not self._memory_recap:
            # The AI reads this session's turns only (memory.session_window):
            # past sessions reach it as the recap, quoted as the past.
            self._memory_recap = await memory_recap(kit, self._room_id)
            prompt = self._session_prompt()  # type: ignore[attr-defined]
            ai_channel.set_system_prompt(prompt)
            if self._vc_agent.worker_channel is not None:
                self._vc_agent.worker_channel.set_system_prompt(prompt)

        voice_binding = await kit.attach_channel(self._room_id, "voice")
        # No tools in the binding's metadata: they come with each turn
        # (ToolSet.turn_config), in this room and in a background task's.
        await kit.attach_channel(self._room_id, "ai", category=ChannelCategory.INTELLIGENCE)
        register_vc_hooks(
            session,
            self,
            tts_filter=tts_filter,
            call_transcription_only=bool(
                self._call_apps and settings.get("vc_call_transcription_only")
            ),
        )
        register_tool_intents(session, self._tool_intents)
        register_agent_hooks(session, self)
        if llm_provider_name == "local":
            register_local_tool_hint(session, self.error_occurred.emit)  # type: ignore[attr-defined]
        return voice_binding

    def _build_vc_backend(self, settings: dict, aec: Any, output_sample_rate: int) -> Any:
        """The session's LocalAudioBackend, on the shared microphone when it fits.

        Subscribed to the shared source, the session can replay what was
        said before it existed — the request that followed the wake word.
        Joining a call, the call's backend instead (``call_mode``), which
        lowers no other application; otherwise the session holds the app's
        audio focus when Settings → Audio asks (``audio_focus``).
        """
        if self._call_apps:
            return build_call_backend(
                settings,
                self._call_apps,
                relayed=self._call_relayed,
                input_sample_rate=VC_INPUT_SAMPLE_RATE,
                output_sample_rate=output_sample_rate,
                block_duration_ms=_BLOCK_MS,
                source=usable_capture_source(self._capture_source, VC_INPUT_SAMPLE_RATE),
            )
        return local_audio_backend(
            input_sample_rate=VC_INPUT_SAMPLE_RATE,
            output_sample_rate=output_sample_rate,
            block_duration_ms=_BLOCK_MS,
            input_device=settings.get("input_device"),
            output_device=settings.get("output_device"),
            aec=aec,
            mute_mic_during_playback=aec is None,
            source=usable_capture_source(self._capture_source, VC_INPUT_SAMPLE_RATE),
            **self._audio_focus_option(settings),
        )

    async def _listen(self, backend: Any, voice: Any, voice_binding: Any) -> None:
        """Open this session on the backend and start capturing the mic.

        With a wake word's replay mark, the backend replays the shared
        source from there, so the words spoken while the session was being
        built reach the STT.  The user's mute is applied before capture
        starts — replay included — so one pressed while the session was
        connecting holds from the first frame.
        """
        spare_audio_from_gc()
        mark = self._capture_since
        metadata = {"capture_since": mark} if mark is not None else None
        if self._call_apps and hasattr(backend, "connect_inputs"):
            session, application = await backend.connect_inputs(
                self._room_id,
                "local-user",
                "voice",
                metadata=metadata,
                application_participant_id="call-audio",
            )
            voice.bind_session(application, self._room_id, voice_binding)
        elif self._call_apps:
            # The released 0.1.0 backend only supplies a mix.
            session = await backend.connect(self._room_id, "call-mix", "voice", metadata=metadata)
            session.metadata["audio_source"] = "mixed"
            self.session_notice.emit(
                "This audio backend mixes both inputs. "
                "Automatic microphone speaker identification is unavailable."
            )
        else:
            session = await backend.connect(
                self._room_id, "local-user", "voice", metadata=metadata
            )
        self._session = session
        self._apply_mic_mute(session)  # type: ignore[attr-defined]
        voice.bind_session(session, self._room_id, voice_binding)
        await backend.start_listening(session)

    # -- STT ---------------------------------------------------------------

    async def _build_stt(self, settings: dict, inference_device: str) -> tuple[Any, str]:
        """Build the STT provider. Returns (stt, provider_name)."""
        stt_provider_name = settings.get("vc_stt_provider", "local")
        stt_language = settings.get("stt_language", "")  # "": detected
        feature = STT_PROVIDER_FEATURES.get(stt_provider_name)
        if feature is not None:
            require(feature)

        build_cloud_stt = CLOUD_STT_BUILDERS.get(stt_provider_name)
        if build_cloud_stt is not None:
            stt = build_cloud_stt(settings, self.loading_status.emit)  # type: ignore[attr-defined]
        else:
            stt = await self._build_local_stt(settings, stt_language, inference_device)

        # Remote providers (gradium, deepgram) may also have warmup
        if stt_provider_name != "local" and hasattr(stt, "warmup"):
            self.loading_status.emit("Warming up STT…")  # type: ignore[attr-defined]
            await warm_up(stt)
        return stt, stt_provider_name

    async def _build_local_stt(
        self, settings: dict, stt_language: str, inference_device: str
    ) -> Any:
        from roomkit.voice.stt import SherpaOnnxSTTProvider

        from roomkit_assistant.model_manager import build_stt_config

        stt_model_id = settings.get("vc_stt_model", "")
        if not stt_model_id:
            raise ValueError(
                "No STT model selected. Download one in Models & components, "
                "then select it in Conversation → Listen."
            )
        stt_translate = settings.get("stt_translate", False)
        stt_key = ("stt", stt_model_id, stt_language, stt_translate, inference_device)
        cached_stt = self._get_cached("stt", stt_key)  # type: ignore[attr-defined]
        if cached_stt is not None:
            logger.info("STT: reusing cached %s", stt_model_id)
            return cached_stt

        await self._evict_cached("stt")  # type: ignore[attr-defined]  # before the next loads
        self.loading_status.emit("Loading STT model…")  # type: ignore[attr-defined]
        local_stt_config = build_stt_config(
            stt_model_id,
            language=stt_language,
            translate=stt_translate,
            provider=inference_device,
        )
        stt = built_with(SherpaOnnxSTTProvider(local_stt_config), local_stt_config)
        logger.info("STT: model=%s, language=%s", stt_model_id, stt_language or "detected")
        if hasattr(stt, "warmup"):
            self.loading_status.emit("Warming up STT model…")  # type: ignore[attr-defined]
            await warm_up(stt)
        self._set_cached("stt", stt_key, stt)  # type: ignore[attr-defined]
        return stt

    # -- TTS ---------------------------------------------------------------

    async def _build_tts(self, settings: dict, inference_device: str) -> tuple[Any, int]:
        """Build the TTS provider. Returns (tts, output_sample_rate)."""
        tts_provider_name = settings.get("vc_tts_provider", "pocket")
        tts_key = _tts_cache_key(settings, tts_provider_name, inference_device)
        cached_tts = self._get_cached("tts", tts_key)  # type: ignore[attr-defined]
        if cached_tts is not None:
            tts, output_sample_rate = cached_tts
            logger.info("TTS: reusing cached %s", tts_provider_name)
        else:
            if is_cached_tts(tts_provider_name):
                # The model it replaces goes first: two on one GPU may not fit.
                await self._evict_cached("tts")  # type: ignore[attr-defined]
            self.loading_status.emit("Loading TTS model…")  # type: ignore[attr-defined]
            tts, output_sample_rate = create_tts_provider(tts_provider_name, settings)
            if hasattr(tts, "warmup"):
                self.loading_status.emit("Warming up TTS model…")  # type: ignore[attr-defined]
                await warm_up(tts)
            # Cache local TTS providers (their models are expensive to load)
            if is_cached_tts(tts_provider_name):
                self._set_cached("tts", tts_key, (tts, output_sample_rate))  # type: ignore[attr-defined]
        logger.info("TTS: provider=%s, sample_rate=%d", tts_provider_name, output_sample_rate)
        return tts, output_sample_rate

    # -- VAD + diarization ------------------------------------------------

    @staticmethod
    def _build_vc_vad(settings: dict, stt_provider_name: str, inference_device: str) -> Any:
        """Build a VAD provider: for local STT, or for a cloud STT that finds no turns."""
        if stt_needs_turn_vad(stt_provider_name):
            return build_turn_vad(settings, inference_device)
        vad_model_id = settings.get("vc_vad_model", "") if stt_provider_name == "local" else ""
        if not vad_model_id:
            return None

        from roomkit_assistant.model_manager import build_vad_config, is_vad_model_downloaded

        if not is_vad_model_downloaded(vad_model_id):
            logger.warning("VAD model %s not downloaded — no VAD", vad_model_id)
            return None

        from roomkit.voice.pipeline.vad import SherpaOnnxVADProvider

        vad_config = build_vad_config(vad_model_id, provider=inference_device, settings=settings)
        logger.info("VAD: %s", vad_model_id)
        return SherpaOnnxVADProvider(vad_config)

    # -- Turn detector ----------------------------------------------------

    async def _build_turn_detector(self, settings: dict, inference_device: str) -> Any:
        """The Smart Turn detector, cached across sessions and loaded before the first turn.

        Loading it imports ``transformers`` (seconds) and the ONNX model; done
        here, off the loop, the first turn no longer waits for it.  Without the
        packages the session runs without it and says so: the detector would
        fail every turn and, after three, never let a turn end.
        """
        config = smart_turn_config(settings, inference_device)
        if config is None:
            return None
        reason = unavailable_reason("smart-turn")
        if reason is not None:
            self.session_notice.emit(f"Turn detection is off for this session. {reason}")  # type: ignore[attr-defined]
            return None
        key = ("turn", config.model_path, config.threshold, config.provider)
        detector = self._get_cached("turn", key)  # type: ignore[attr-defined]
        if detector is not None:
            return detector
        detector = build_turn_detector(config)
        self.loading_status.emit("Loading turn detector…")  # type: ignore[attr-defined]
        try:
            await asyncio.to_thread(detector.warmup)
        except Exception as exc:
            logger.exception("Smart Turn failed to load")
            self.session_notice.emit(f"Turn detection is off for this session: {exc}")  # type: ignore[attr-defined]
            return None
        self._set_cached("turn", key, detector)  # type: ignore[attr-defined]
        return detector

    # -- Skills + session info -------------------------------------------

    async def _load_all_skills(self, settings: dict, toolset: ToolSet) -> Any:
        """The session's skills: the user's own, then those its MCP servers
        publish (``mcp_skills``), once they are connected.  None when none."""
        registry = self._load_skills(settings)
        servers = self._mcp.skill_servers() if self._mcp is not None else []
        if not servers:
            return registry
        from roomkit_assistant.mcp_skills import add_served_skills

        self.loading_status.emit("Reading MCP skills…")  # type: ignore[attr-defined]
        approvals = self._skill_approvals
        approvals.set_servers({served.label: served.name for served in servers})
        return await add_served_skills(
            registry,
            servers,
            approve_execution=approvals.approve,
            # A CLI tool starts a program: on a served skill's behalf, it asks first.
            execution_tools=[tool["name"] for tool in toolset.cli],
            notice=self.mcp_status.emit,  # type: ignore[attr-defined]
        )

    def _load_skills(self, settings: dict) -> Any:
        try:
            from roomkit_assistant.skill_manager import build_registry

            sources = json.loads(settings.get("skill_sources", "[]"))
            enabled = json.loads(settings.get("enabled_skills", "[]"))
            if not sources or not enabled:
                return None
            self.loading_status.emit("Loading skills…")  # type: ignore[attr-defined]
            registry = build_registry(sources, enabled, notice=self.session_notice.emit)  # type: ignore[attr-defined]
            if registry.skill_count == 0:
                return None
            logger.info("Skills loaded: %s", ", ".join(registry.skill_names))
            return registry
        except Exception as exc:
            logger.exception("Failed to load skills")
            self.session_notice.emit(f"Skills are off for this session: {exc}")  # type: ignore[attr-defined]
            return None


def _voice_note(settings: dict) -> str:
    """What the prompt says about the session's voice: the audio tags it
    performs, and what its TTS needs of a reply (Vui: English)."""
    tags = audio_tags_note(settings)
    logger.info("Audio tags: %s", "in the prompt" if tags else "off")
    needs = tts_prompt_note(settings.get("vc_tts_provider", "pocket"), settings)
    return "\n\n".join(note for note in (tags, needs) if note)


def _build_voice_channel(
    stt: Any, tts: Any, backend: Any, pipeline: Any, tts_filter: Any, ending: Any = None
) -> Any:
    """The session's VoiceChannel.

    close_providers=False: the engine owns the STT/TTS lifecycle (it reuses
    cached models across sessions and closes TTS itself to avoid a
    double-aclose hang), so close() must not close them.  The backend is
    still closed by close().

    pipeline_speakers with diarization: each transcription carries the voice
    heard the longest over its own utterance (``speaker`` / ``sender_name``).
    roomkit refuses it without a diarization stage, which needs the VAD.
    """
    from roomkit import VoiceChannel

    from roomkit_assistant.call_channel import CallVoiceChannel

    channel = CallVoiceChannel if hasattr(backend, "connect_inputs") else VoiceChannel
    return channel(
        "voice",
        stt=stt,
        tts=tts,
        backend=backend,
        pipeline=pipeline,
        tts_filter=tts_filter,
        tts_context=tts_context(tts),
        close_providers=False,
        pipeline_speakers=pipeline.diarization is not None,
        session_ending=ending,
    )


# ---------------------------------------------------------------------------
# TTS cache key (module-level — no engine state)
# ---------------------------------------------------------------------------

# Built from a reference recording of the voice to clone (tts/qwen3.py)
# rather than from a model id alone.
_VOICE_CLONING_TTS = frozenset({"qwen3"})


def _tts_cache_key(settings: dict, provider: str, device: str) -> tuple:
    """Everything a cached TTS was built from, so a change rebuilds it.

    A voice-cloning TTS speaks with the reference it was built from: its key
    carries the reference file — path and modification time, so a recording
    replaced in place counts — and its transcript.
    """
    key: tuple = ("tts", provider, device, *tts_cache_fields(provider, settings))
    if provider not in _VOICE_CLONING_TTS:
        return key
    ref_audio = settings.get("vc_tts_ref_audio", "")
    try:
        ref_mtime: int | None = os.stat(ref_audio).st_mtime_ns if ref_audio else None
    except OSError:
        ref_mtime = None
    return (*key, ref_audio, ref_mtime, settings.get("vc_tts_ref_text", ""))


# ---------------------------------------------------------------------------
# Usage accounting helpers (module-level — no engine state)
# ---------------------------------------------------------------------------


def _usage_int(usage: dict, key: str) -> int:
    """A usage counter as int, treating absent/None/garbage as zero."""
    try:
        return int(usage.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def _model_pricing(provider: Any) -> Any:
    """The active model's catalog ``ModelPricing``, or None when unknown.

    ``catalog_entry()`` returns None for ids the offline catalog does not
    carry (local/custom models); vLLM providers ship an empty catalog on
    purpose.  Never raises — pricing is decoration, not session-critical.
    """
    try:
        entry = provider.catalog_entry()
    except Exception:
        return None
    return getattr(entry, "pricing", None) if entry is not None else None


def _turn_retry_policy() -> Any:
    """Provider SDKs no longer retry (Anthropic stopped in roomkit 0.96); a
    429/529 would fail the turn into silence.  Retries only run while
    nothing has been streamed, so none is heard."""
    from roomkit.models import RetryPolicy

    return RetryPolicy(max_retries=2, base_delay_seconds=0.5, max_delay_seconds=4.0)


def _background_worker_channel(
    settings: dict,
    agent: Any,
    system_prompt: str,
    toolset: ToolSet,
    skills_registry: Any,
    engine: Any,
) -> Any:
    """The AIChannel background tasks run on when they have a model of their
    own: the session's prompt, tools and skills, that model's reasoning
    (``llm_settings``) and Tool Search.  No speak policy: it talks to nobody."""
    from roomkit.channels import AIChannel

    name = agent.worker_provider
    return AIChannel(
        BACKGROUND_WORKER,
        provider=agent.worker,
        system_prompt=system_prompt,
        tool_handler=engine._handle_tool_call,
        config_provider=toolset.turn_config(),
        skills=skills_registry,
        retry_policy=_turn_retry_policy(),
        # The sentence the chat shows for each call (ToolCall.intent).
        tool_call_intents=True,
        **reasoning_options(llm_settings(settings, "background"), name),
        **toolset.channel_options(),
        **tool_search_options(settings, realtime=False, local_model=name in LOCAL_LLMS),
    )
