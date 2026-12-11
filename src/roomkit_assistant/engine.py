"""Async engine wrapping roomkit — emits Qt signals for the UI.

The heavy lifting lives in sibling modules:

* :mod:`roomkit_assistant.engine_audio` — pure-function pipeline builders.
* :mod:`roomkit_assistant.engine_callbacks` — provider / transport callback mixin.
* :mod:`roomkit_assistant.engine_tools` — tool dispatch + attitude + desktop tools mixin.
* :mod:`roomkit_assistant.engine_realtime` — Gemini / OpenAI realtime startup mixin.
* :mod:`roomkit_assistant.engine_vc` — classic STT → LLM → TTS startup mixin.
* :mod:`roomkit_assistant.engine_text` — typed requests and streamed AI replies.

This file keeps only the Engine class shell: signals, state, session
dispatcher, teardown, and the roomkit-voice error-log bridge.
"""

from __future__ import annotations

import asyncio
import collections
import gc
import inspect
import logging
import weakref
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from PySide6.QtCore import QObject, QTimer, Signal

from roomkit_assistant import desktop_context
from roomkit_assistant.acp_model import MODEL_TOOL
from roomkit_assistant.acp_projects import acp_projects
from roomkit_assistant.audio_focus import SETTING_KEYS as AUDIO_FOCUS_SETTINGS
from roomkit_assistant.audio_focus import OtherApps
from roomkit_assistant.builtin_tools import BUILTIN_TOOLS
from roomkit_assistant.cleanup import cleanup_stale_fds, post_cleanup_monitor, registered_fds
from roomkit_assistant.cli_tools import CliToolManager
from roomkit_assistant.cli_tools_config import enabled_cli_tools
from roomkit_assistant.desktop_tools import desktop_tools
from roomkit_assistant.engine_callbacks import CallbackMixin
from roomkit_assistant.engine_realtime import RealtimeMixin
from roomkit_assistant.engine_state import EngineState
from roomkit_assistant.engine_text import TextMixin
from roomkit_assistant.engine_tools import ToolMixin
from roomkit_assistant.engine_vc import VoiceChannelMixin
from roomkit_assistant.file_tools import FILE_TOOL_NAMES, FileTools
from roomkit_assistant.image_generation import (
    GENERATE_IMAGE_TOOL,
    create_image_studio,
    images_requested,
)
from roomkit_assistant.images import ImageAttachment
from roomkit_assistant.mcp_config import enabled_mcp_servers
from roomkit_assistant.mcp_manager import MCPManager
from roomkit_assistant.session_kit import SessionKit
from roomkit_assistant.session_models import SessionModel
from roomkit_assistant.session_standby import SessionStandby
from roomkit_assistant.skill_approval import SkillApprovals
from roomkit_assistant.tool_catalog import disabled_tools
from roomkit_assistant.tool_catalog import group_of as tool_group_of
from roomkit_assistant.toolset import ToolSet, reachable_mcp_tools, tool_summaries
from roomkit_assistant.watchdog import SessionWatchdog
from roomkit_assistant.web_tools import WEB_TOOL_NAMES, WebTools

if TYPE_CHECKING:
    from roomkit_assistant.acp_agents import ACPAgents

logger = logging.getLogger(__name__)

# The telemetry settings the app's kit is built with (engine_audio.build_telemetry).
_KIT_TELEMETRY = (
    "telemetry_provider",
    "telemetry_sensitive_data",
    "otlp_endpoint",
    "otlp_protocol",
    "otlp_service_name",
)


def kit_config(settings: dict | None) -> tuple:
    """What the app's kit is built from (``Engine._build_kit``): the
    conversation store, when memory is on, and the telemetry.  A session
    whose settings change it runs on a kit built anew."""
    from roomkit_assistant.memory import memory_active

    settings = settings or {}
    memory = bool(settings) and memory_active(settings)
    return (memory, *(settings.get(key) for key in _KIT_TELEMETRY))


# ---------------------------------------------------------------------------
# Voice error log handler — surfaces roomkit errors in the chat
# ---------------------------------------------------------------------------


# roomkit's continuous STT logs this when its stream drops, then opens another:
# the session goes on, so the chat says so rather than showing an error.
_STT_STREAM_DROPPED = "Continuous STT stream error for session %s"
STT_RECONNECT_NOTICE = "Speech recognition dropped and is reconnecting: {cause}"


class _VoiceErrorLogHandler(logging.Handler):
    """Intercept ERROR logs from roomkit.voice and emit on the engine signal.

    This lets the UI show STT/TTS connection errors (e.g. "insufficient
    credits") that roomkit catches internally and retries silently.  A
    streaming STT that dropped is a notice: roomkit reconnects it.
    Debounces repeated identical messages.
    """

    def __init__(self, engine: Engine) -> None:
        super().__init__(level=logging.ERROR)
        self._engine_ref: weakref.ref = weakref.ref(engine)
        self._last_msg = ""

    def reset(self) -> None:
        """Clear the debounce state so the next error is guaranteed to emit.

        Called by ``Engine.stop()`` so errors from a new session aren't
        debounced against stale messages from the previous one.
        """
        self._last_msg = ""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            engine = self._engine_ref()
            if engine is None or engine._state != EngineState.ACTIVE:
                return
            msg = record.getMessage()
            # Extract the root cause from the traceback if present
            if record.exc_info and record.exc_info[1]:
                cause = str(record.exc_info[1])
                # Use the exception message — more user-friendly
                msg = cause
            # Debounce identical messages
            if msg == self._last_msg:
                return
            self._last_msg = msg
            if record.msg == _STT_STREAM_DROPPED:
                engine.session_notice.emit(STT_RECONNECT_NOTICE.format(cause=msg))
            else:
                engine.error_occurred.emit(msg)
            # Voice errors (especially TTS WebSocket disconnects) can leave
            # orphaned anyio timer callbacks in qasync → 100% CPU.
            # Schedule a lightweight cleanup (timers only — FDs still needed).
            try:
                loop = asyncio.get_running_loop()
                loop.call_later(0.5, lambda: cleanup_stale_fds(timers_only=True))
            except RuntimeError:
                pass  # no running loop (called from non-main thread)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------


class Engine(CallbackMixin, ToolMixin, RealtimeMixin, VoiceChannelMixin, TextMixin, QObject):
    """Manages roomkit voice sessions and text requests, bridging events to Qt."""

    state_changed = Signal(str)  # idle / connecting / active / error
    transcription = Signal(str, str, bool, str)  # text, role, is_final, speaker_name
    speaker_identified = Signal(str, float)  # speaker_name, confidence
    mic_audio_level = Signal(float)  # 0.0-1.0
    speaker_audio_level = Signal(float)  # 0.0-1.0
    user_speaking = Signal(bool)
    ai_speaking = Signal(bool)
    # roomkit cut the assistant's voice (barge-in): ms of the reply heard, -1 unknown
    reply_interrupted = Signal(int)
    # The user started speaking over the reply of a full-duplex voice
    # (GPT-Live), which handles that alone: its entry ends, marked.
    reply_talked_over = Signal()
    text_reply_stopped = Signal()
    error_occurred = Signal(str)
    component_missing = Signal(str, str)  # feature key, what the chat says
    key_missing = Signal(str)  # what the chat says: the provider's key is not set
    tool_started = Signal(object)  # ToolCall
    tool_finished = Signal(object)  # ToolResult, matched by invocation ID
    images_shown = Signal(object)  # tuple[ImageAttachment, ...] the assistant drew or took
    mcp_status = Signal(str)  # MCP status message
    desktop_sharing_changed = Signal(bool)
    session_notice = Signal(str)  # non-fatal session info shown in the chat
    session_timed_out = Signal(str)  # why a session nobody used is closing
    loading_status = Signal(str)  # loading progress message
    session_info = Signal(dict)  # {provider, model, tools, failed_servers}
    session_cost = Signal(dict)  # {cost_usd: float|None, input_tokens, output_tokens}
    attitude_changed = Signal(str)  # attitude name (empty string = cleared)
    speaker_named = Signal(str, str)  # voice ("Speaker A"), what it is called now
    acp_permission = Signal(object)
    summary_progress = Signal(str, str, str)  # room, delegated task id, reply phase
    text_followup = Signal(str, str)  # room, assistant commentary on a proactive delivery
    acp_activity = Signal(object)  # ACPTask from the application's workers
    acp_result = Signal(str, str, str, str)  # room, project, status, output
    skill_approval_requested = Signal(object)  # SkillApproval: may a program run?

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        # The app's roomkit kit, for its lifetime: built at the first session
        # over the conversation store, closed when the app quits (shutdown).
        # Each session attaches to it (_session_kit) and takes it all off.
        self._kit: Any = None
        self._acp: ACPAgents | None = None
        # What the kit was built from (kit_config), and the durable store it
        # runs over (None: in memory, conversation memory off).
        self._kit_config: tuple | None = None
        self._kit_store: Any = None
        # What the session attached to the kit: its channels, hooks, sources.
        self._session_kit: SessionKit | None = None
        # Other applications lowered while a Live session lasts (Settings → Audio): the
        # app's one audio focus, closed when the app quits.
        self._other_apps = OtherApps()
        self._desktop_context: desktop_context.DesktopContext | None = None
        self._channel: Any = None
        self._ai_channel: Any = None
        # The conversation's LLM provider: the engine's to close, not the
        # AIChannel's (``_close_ai_provider``).
        self._ai_provider: Any = None
        self._session: Any = None
        self._transport: Any = None
        self._backend: Any = None  # LocalAudioBackend for voice channel mode
        self._stt: Any = None
        self._tts: Any = None
        self._mcp: MCPManager | None = None
        # The next session's MCP servers, connected ahead while the wake word
        # is on, with these settings (keep_ready).
        self._standby = SessionStandby()
        self._standby_settings: dict | None = None
        self._cli: CliToolManager | None = None
        # Questions before a program runs for a skill an MCP server serves.
        self._skill_approvals = SkillApprovals(
            lambda approval: self._safe_emit(self.skill_approval_requested, approval),
            lambda text: self._safe_emit(self.session_notice, text),
        )
        self._mic_muted = False
        # Join a call: the app's relay of the user's voice (set_call_relay), the call's apps.
        self._call_relay: Any = None
        self._call_apps: list[tuple[str, str]] = []
        self._state = EngineState.IDLE
        self._text_request: str | None = None
        self._text_images: tuple[ImageAttachment, ...] = ()
        self._resume_image_entries: list[dict] = []
        self._text_vision = False
        self._text_ready = False
        self._cancelling_text_response = False
        self._session_generation = 0
        self._room_id = f"conversation-{uuid4().hex}"
        # When this session began in its room (UTC): recall leaves out what it said since.
        self._session_since = datetime.now(UTC)
        self._resume_context = ""
        self._attitude: str = ""  # full description text (injected into prompt)
        self._attitude_name: str = ""  # short display name for the header
        # User's base system prompt (without attitude) — captured at session
        # start so mid-session attitude changes can recompute the full
        # prompt without reaching into channel internals.
        self._base_system_prompt: str = ""
        # Past sessions as the model reads them (memory.memory_recap), between
        # the base prompt and the attitude: an attitude change keeps it.
        self._memory_recap: str = ""
        # The settings the session started with; mid-session lookups read
        # this, never load_settings() and its keyring round-trip.
        self._session_settings: dict = {}
        # Diarization state
        self._diarization: Any = None
        self._primary_speaker_mode: bool = False
        self._primary_speaker_name: str = ""
        # The voices the STT tells apart (Muse); None when it does not.
        self._speakers: Any = None
        # Realtime partial transcription accumulator: Gemini/OpenAI send
        # incremental fragments, but the UI expects full accumulated text.
        self._partial_buffers: dict[str, str] = {}  # role → accumulated text
        # Model cache: persist heavy ONNX models across sessions to avoid
        # reloading STT / TTS / diarization on every conversation start.
        # Maps type → (cache_key_tuple, provider_instance).
        self._cached_models: dict[str, tuple[tuple, Any]] = {}
        self._cleanup_monitor_task: asyncio.Task | None = None
        # FDs the loop watched before the session: the app's own sockets,
        # which the end-of-session FD cleanup must leave alone.
        self._fds_before_session: frozenset[int] = frozenset()
        # The session start in flight, which stop() cancels (see start()).
        self._start_task: asyncio.Task[None] | None = None
        # A start waiting for the typed session before it to close; a stop()
        # asked for meanwhile drops it.
        self._start_waiting = False
        # Tasks explicitly spawned by the engine.  Avoid sweeping
        # asyncio.all_tasks(): UI/settings/dictation tasks may legitimately
        # start while a voice session is active and must not be cancelled by
        # session cleanup.
        self._owned_tasks: set[asyncio.Task[Any]] = set()

        self._pending_tool_calls: int = 0
        # Each call's intent by call id, from BEFORE_TOOL_USE until its
        # handler shows the call (register_tool_intents).
        self._tool_intents: dict[str, str] = {}
        # Background tasks the Voice Channel agent started and that have not
        # ended (agent_hooks): the idle hang-up waits for them.
        self._background_tasks: int = 0
        self._watchdog = SessionWatchdog(self)

        # Shared microphone, when one is available: the session subscribes to
        # it instead of taking the device, so speech captured before the
        # session existed can be replayed into it.
        self._capture_source: Any = None
        self._capture_since: Any = None

        # Session usage/cost accounting, both modes.  _ai_pricing is the
        # active LLM's ModelPricing, or None where the offline catalog has no
        # price — every realtime model, whose sessions show tokens only.
        self._ai_pricing: Any = None
        # The background tasks' model's, when they run on one of their own.
        self._task_pricing: Any = None
        # The Voice Channel agent's parts (speak policy …) and the clients
        # they opened, closed after the kit (vc_agent.VCAgent).
        self._vc_agent: Any = None
        # The image provider generate_image draws with (image_generation.py),
        # and whether an image's cost was priced into the session's.
        self._images: Any = None
        self._images_priced = False
        # The session's file and web tools (file_tools.py, web_tools.py), and
        # the app tools the user turned off (tool_catalog.py), which the
        # engine refuses even when a model calls one by its name.
        self._files: Any = None
        self._web: Any = None
        self._disabled_tools: frozenset[str] = frozenset()
        # Why the live session cannot take an image the user shares, "" when
        # it can: its model sees (Voice Channel), its voice injects (realtime).
        self._live_images_reason = ""
        self._usage_cost: float = 0.0
        self._usage_in: int = 0
        self._usage_out: int = 0

        # Log handler to surface roomkit voice errors in the UI
        self._log_handler = _VoiceErrorLogHandler(self)
        logging.getLogger("roomkit.voice").addHandler(self._log_handler)

        # Speaker RMS queue: audio arrives in bursts from the provider but
        # plays back at a steady 20 ms cadence.  We split incoming chunks
        # into block-sized RMS values and drain them with a timer that
        # matches the real playback rate.
        self._spk_rms_queue: collections.deque[float] = collections.deque(maxlen=200)
        self._spk_timer = QTimer(self)
        self._spk_timer.setInterval(20)  # one playback block
        self._spk_timer.timeout.connect(self._drain_speaker_level)

    # -- model cache ---------------------------------------------------------

    def _get_cached(self, model_type: str, cache_key: tuple) -> Any | None:
        """Return a cached provider if the key matches, else None."""
        entry = self._cached_models.get(model_type)
        if entry is not None and entry[0] == cache_key:
            return entry[1]
        return None

    def _set_cached(self, model_type: str, cache_key: tuple, provider: Any) -> None:
        self._cached_models[model_type] = (cache_key, provider)

    async def _evict_cached(self, model_type: str) -> None:
        """Drop and close what the cache holds for *model_type*, before a new one loads.

        No session uses it: a session closes what it does not share with the
        cache (``_close_session_models``).  Vui, dropped unclosed, would leave
        its thread and torch's inference mode behind.
        """
        entry = self._cached_models.pop(model_type, None)
        if entry is None:
            return
        provider = entry[1][0] if model_type == "tts" else entry[1]
        close = getattr(provider, "close", None)
        if close is None:
            return
        try:
            closing = close()
            if inspect.isawaitable(closing):  # the diarization's is not
                await closing
        except Exception:
            logger.exception("cleanup: cached %s.close() failed", model_type)

    async def shutdown(self) -> None:
        """End the session, whoever began to, and release the cached models:
        the app is quitting.  The caller bounds the wait."""
        while self._state != EngineState.IDLE:
            await self.stop()  # returns at once while another one runs
            await asyncio.sleep(0.02)
        self._standby_settings = None
        await self._standby.close()
        await self._cancel_cleanup_monitor()
        for model_type in list(self._cached_models):
            await self._evict_cached(model_type)
        await self._close_kit()
        await self._other_apps.close()

    def _is_cached_instance(self, model_type: str, provider: Any) -> bool:
        """Whether *provider* is the instance the cache keeps for the next session."""
        entry = self._cached_models.get(model_type)
        if entry is None:
            return False
        cached = entry[1]
        if model_type == "tts":
            cached = cached[0]  # cached with its output sample rate
        return cached is provider

    async def _close_session_models(self) -> None:
        """Close this session's STT and TTS, but never the cached instances.

        The VoiceChannel is built with close_providers=False, so its close()
        leaves STT/TTS alone (avoids a double aclose, e.g. ElevenLabs's httpx
        client hang): the engine closes them.  What the cache holds survives
        for the next session; anything else — a cloud provider, or a local
        one the cache has since replaced — is this session's to close.
        """
        for model_type, provider in (("tts", self._tts), ("stt", self._stt)):
            if provider is None or self._is_cached_instance(model_type, provider):
                continue
            close = getattr(provider, "close", None)
            if close is None:
                continue
            try:
                await close()
            except Exception:
                logger.exception("cleanup: %s.close() failed", model_type)

    def _create_owned_task(
        self,
        coro: Any,
        *,
        name: str | None = None,
    ) -> asyncio.Task[Any]:
        """Create an asyncio task owned by the engine lifecycle."""
        task = asyncio.create_task(coro, name=name)
        self._owned_tasks.add(task)
        task.add_done_callback(self._owned_tasks.discard)
        return task

    async def _cancel_owned_tasks(self) -> None:
        """Cancel engine-owned background tasks without touching unrelated tasks."""
        current = asyncio.current_task()
        tasks = [task for task in self._owned_tasks if task is not current and not task.done()]
        if not tasks:
            return
        for task in tasks:
            logger.info("cleanup: cancelling owned task: %s", task.get_name() or task)
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    @property
    def state(self) -> EngineState:
        return self._state

    @property
    def is_text(self) -> bool:
        return self._text_request is not None

    @property
    def live_images_unavailable(self) -> str:
        """Why images cannot be shared in the live session, "" when they can."""
        return self._live_images_reason

    def share_images(self, images: tuple[ImageAttachment, ...]) -> None:
        """Images the user shares while Live: a turn of theirs, answered aloud."""
        self._create_owned_task(self._share_images(images), name="share_images")

    async def _share_images(self, images: tuple[ImageAttachment, ...]) -> None:
        """Into the realtime provider's session, or into the Voice Channel's
        room as the user's message, which the conversation model sees."""
        channel, session = self._channel, self._session
        if not images or channel is None or session is None or self._kit is None:
            return
        if self._images is not None:
            self._images.last = images[-1]  # what "change it" edits next
        try:
            inject = getattr(channel, "inject_image", None)
            if inject is not None:  # a realtime voice
                for index, image in enumerate(images):
                    # One answer, once the last image is in.
                    await inject(
                        session,
                        image.bytes(),
                        image.mime_type,
                        silent=index < len(images) - 1,
                    )
                return
            from roomkit.models import InboundMessage

            from roomkit_assistant.image_messages import message_content

            await self._kit.process_inbound(
                InboundMessage(
                    channel_id="voice",
                    sender_id="local-user",
                    content=message_content("", images),
                ),
                room_id=self._room_id,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Sharing images failed: %s", exc)
            self.session_notice.emit(f"The image could not be shared: {exc}")

    @property
    def text_session_open(self) -> bool:
        return self.is_text and self._text_ready

    def _set_state(self, state: EngineState) -> None:
        """Assign the session state and notify the UI."""
        self._state = state
        if state == EngineState.STOPPING and not self._cancelling_text_response:
            self.stop_desktop_sharing()
        if state == EngineState.ACTIVE and (notice := self._other_apps.failure_notice()):
            self.session_notice.emit(notice)
        self.state_changed.emit(state)

    def wake_word_heard(self) -> None:
        """A session is starting because the phrase was heard: other applications go down
        now, as Settings → Audio asks, before the session holds them down itself, until
        :meth:`wake_word_start_ended`."""
        from roomkit_assistant.settings import load_setting

        self._other_apps.wake_word_heard({key: load_setting(key) for key in AUDIO_FOCUS_SETTINGS})

    def wake_word_start_ended(self) -> None:
        """The start the phrase began has ended. Live, the session holds the focus itself;
        failed, cancelled or refused, nothing does and the others come back. Never on a
        state change: from a ready text session the start stops it first."""
        self._other_apps.release_wake_word()

    def _audio_focus_option(self, settings: dict) -> dict:
        """``audio_focus`` for a Live session's local transport, when Settings → Audio lowers
        the other applications and this install can: never passed otherwise, so a roomkit
        without the audio focus still opens the session."""
        focus = self._other_apps.for_session(settings)
        return {} if focus is None else {"audio_focus": focus}

    def stop_desktop_sharing(self) -> None:
        """Revoke this session's access, including its next typed turns."""
        context, self._desktop_context = self._desktop_context, None
        if context is not None:
            context.close()
            self.desktop_sharing_changed.emit(False)

    def set_mic_muted(self, muted: bool) -> None:
        self._mic_muted = muted
        self._apply_mic_mute(self._session)

    def name_speaker(self, voice: str, name: str) -> None:
        """Put *name* on one of the voices the STT tells apart ("Speaker B");
        an empty name gives it back its label.  No-op outside such a session."""
        from roomkit_assistant.speaker_naming import name_voice

        name_voice(self, voice, name)

    def _apply_mic_mute(self, session: Any) -> None:
        """Hold *session*'s microphone to the user's mute.

        Both modes capture through a LocalAudioBackend — the realtime
        transport or the voice channel's backend — and it drops a muted
        session's frames before anything reads them.  A mute pressed while
        connecting has no session to reach yet: each start path applies it
        again as soon as its session exists.
        """
        backend = self._transport or self._backend
        if backend is None or session is None:
            return
        try:
            backend.set_input_muted(session, self._mic_muted)
        except Exception:
            logger.debug("set_input_muted failed", exc_info=True)

    # -- lifecycle dispatcher ------------------------------------------------

    def set_capture_source(self, source: Any) -> None:
        """Use a shared microphone rather than opening the device per session.

        Its lifecycle stays with the caller — the engine only subscribes.
        """
        self._capture_source = source

    def keep_ready(self, settings: dict | None) -> None:
        """Prepare each session to come ahead, as *settings* say; None stops.

        What can be done before a session is (``session_standby``) then no
        longer delays it.  Not while one runs: its end prepares the next.
        """
        self._standby_settings = settings
        if settings is None:
            self._standby.discard()
        elif self._state in (EngineState.IDLE, EngineState.ERROR):
            self._standby.prepare(settings)

    def set_call_relay(self, relay: Any) -> None:
        """The ``call_mode.CallRelay`` carrying the user's voice into the call between
        sessions. Its lifecycle stays with the caller: while it runs, a call session leaves
        the user's voice to it."""
        self._call_relay = relay

    @property
    def _call_relayed(self) -> bool:
        return self._call_relay is not None and self._call_relay.running

    @property
    def in_call(self) -> bool:
        """Whether this session joined a call (Join a call)."""
        return bool(self._call_apps)

    def _find_call(self, settings: dict) -> bool:
        """Whether this session joins a call (``call_mode.find_call``). The relay is opened
        for it first: the session leaves the user's voice to it once it runs."""
        from roomkit_assistant.call_mode import find_call

        self._call_apps = find_call(settings)
        if self._call_apps:
            self.stop_desktop_sharing()
        if self._call_apps and self._call_relay is not None:
            self._call_relay.poll()
        return self.in_call

    async def start(
        self,
        settings: dict,
        capture_since: Any = None,
        *,
        conversation_id: str | None = None,
        resume_context: str = "",
        text: str | None = None,
        images: tuple[ImageAttachment, ...] = (),
        resume_image_entries: list[dict] | None = None,
    ) -> None:
        """Open a session.

        Args:
            settings: The configuration snapshot for this session.
            capture_since: Replay mark from the shared source. Set when the
                session was opened by a wake word, so the words already
                spoken reach the provider instead of being lost to the
                handshake.
            conversation_id: Room for this thread; omitted for a fresh one.
            resume_context: Fenced transcript of earlier turns in this thread.
            text: A typed message; opens an AI channel without starting audio.
            images: Attachments for the typed message; text may be empty.
            resume_image_entries: Saved messages supplying recent visual context.
        """
        if self._state not in (EngineState.IDLE, EngineState.ERROR, EngineState.READY):
            return
        if text is not None and not text.strip() and not images:
            return
        reuse = (
            self._state == EngineState.READY
            and text is not None
            and conversation_id == self._room_id
            and settings == self._session_settings
        )
        if self._state == EngineState.READY and not reuse:
            self._start_waiting = True
            await self.stop()
            if not self._start_waiting:
                return  # stopped again meanwhile: the window was closed
            self._start_waiting = False
        self._text_request = text
        self._text_images = images
        self._session_generation += 1
        self._room_id = conversation_id or f"conversation-{uuid4().hex}"
        if not reuse:
            self._desktop_context = desktop_context.DesktopContext.for_session(
                settings,
                realtime=text is None and settings.get("conversation_mode") != "voice_channel",
            )
            self._session_since = datetime.now(UTC)
            self._resume_context = resume_context
            self._resume_image_entries = list(resume_image_entries or [])
        # Claimed before any await: from here a second start() is refused.
        self._set_state(EngineState.CONNECTING)
        self._session_settings = dict(settings)
        if not reuse:
            self._fds_before_session = registered_fds()
        self._capture_since = capture_since
        self._mic_muted = False
        # Re-attach the log handler (removed during cleanup)
        voice_logger = logging.getLogger("roomkit.voice")
        if self._log_handler not in voice_logger.handlers:
            self._log_handler._engine_ref = weakref.ref(self)
            voice_logger.addHandler(self._log_handler)

        if not reuse:
            self._ai_pricing = None
            self._task_pricing = None
            self._images_priced = False
            self._usage_cost = 0.0
            self._usage_in = 0
            self._usage_out = 0

        # Its own task, so stop() can cancel it wherever it is waiting.
        task = asyncio.create_task(self._open_session(settings), name="engine_start")
        self._start_task = task
        try:
            await task
        except asyncio.CancelledError:
            if not self._caller_cancelled():
                return  # stop() cancelled the start, and tears it down
            await self.stop()
            raise
        finally:
            self._start_task = None

    async def _open_session(self, settings: dict) -> None:
        if self._text_request is not None:
            if self._text_ready:
                await self._send_text_turn(self._text_request)
            else:
                await self._start_text(settings, self._text_request)
            return
        mode = settings.get("conversation_mode", "realtime")
        if mode == "voice_channel":
            await self._start_voice_channel(settings)
        else:
            await self._start_realtime(settings)

    @staticmethod
    def _caller_cancelled() -> bool:
        task = asyncio.current_task()
        return task is not None and task.cancelling() > 0

    def _tool_group(self, name: str) -> str:
        """Where a tool comes from, as the session panel groups it: the app's
        own by their group in Integrations → Tools, then CLI tools, then the
        MCP server that serves it."""
        if group := tool_group_of(name):
            return group
        if self._cli is not None and self._cli.has_tool(name):
            return "CLI tools"
        if self._mcp is not None and (server := self._mcp.get_tool_server(name)):
            return str(server)
        return "Other tools"

    def _emit_session_info(
        self,
        *,
        provider: str,
        model: str,
        tools: list[dict],
        skills_registry: Any,
        mode: str,
        models: list[SessionModel],
        agent: list[dict] | None = None,
    ) -> None:
        """Tell the UI's session panel what this session runs: models by role,
        tools, skills, the agent's turn-taking, the MCP servers that failed —
        and the attitude."""
        skill_info: list[dict] = []
        if skills_registry and skills_registry.skill_count > 0:
            skill_info = [
                {"name": m.name, "description": m.description}
                for m in skills_registry.all_metadata()
            ]
        if self._images is not None:
            models = [
                *models,
                {
                    "role": "Images",
                    "provider": self._images.provider_name,
                    "model": self._images.model,
                    "description": "Draws when asked (generate_image).",
                },
            ]
        info: dict = {
            "provider": provider,
            "model": model,
            "mode": mode,
            "models": models,
            "tools": [
                {**summary, "group": self._tool_group(summary["name"])}
                for summary in tool_summaries(tools)
            ],
            "skills": skill_info,
        }
        if self._session_kit is not None and self._session_kit.acp_tools:
            # A registered ACP tool takes precedence over an MCP namesake.
            acp = tool_summaries(self._session_kit.acp_tools)
            names = {item["name"] for item in acp}
            info["tools"] = [t for t in info["tools"] if t["name"] not in names]
            info["tools"].extend({**t, "group": "ACP agents"} for t in acp)
        if agent:
            info["agent"] = list(agent)
        if self._mcp and self._mcp.failed_servers:
            info["failed_servers"] = list(self._mcp.failed_servers)
        self.session_info.emit(info)
        if self._attitude_name:
            self.attitude_changed.emit(self._attitude_name)

    def _build_kit(self, kit_cls: type, settings: dict | None) -> tuple[Any, Any]:
        """A RoomKit with the settings' telemetry and, when memory is on, its store.

        Returns ``(kit, store)``; ``store`` is None without persistent memory
        (roomkit then keeps its own in-memory store).
        """
        from roomkit_assistant.engine_audio import build_telemetry
        from roomkit_assistant.memory import build_store

        telemetry = build_telemetry(settings) if settings else None
        store = build_store(settings) if settings else None
        kit = kit_cls(telemetry=telemetry, store=store) if store else kit_cls(telemetry=telemetry)
        return kit, store

    async def _attach_session(
        self, kit_cls: type, settings: dict | None
    ) -> tuple[SessionKit, Any]:
        """The session's hold on the app's kit (``session_kit``), and the
        durable store the kit runs over (None: in memory).

        *kit_cls* builds the kit when the app has none yet.  The hold lasts
        until the session's teardown: a realtime retry keeps it.
        """
        if self._session_kit is None:
            kit = await self._app_kit(kit_cls, settings)
            session = self._session_kit = SessionKit(kit)
            projects = acp_projects(settings)
            if self._acp is None and projects:
                from roomkit_assistant.acp_agents import ACPAgents

                self._acp = ACPAgents(
                    kit,
                    self.acp_permission.emit,
                    self.acp_result.emit,
                    self.acp_activity.emit,
                    partial(self._safe_emit, self.summary_progress),
                )
            if self._acp is not None:
                session.acp = self._acp
                session.projects = await self._acp.configure(projects, self.session_notice.emit)
            if self._call_apps:
                from roomkit_assistant.call_mode import register_call_routes

                register_call_routes(session, self)
        return self._session_kit, self._kit_store

    async def _app_kit(self, kit_cls: type, settings: dict | None) -> Any:
        """The app's kit: built at the first session, and again when a
        session's settings change what it is built from (conversation memory,
        telemetry, ``kit_config``) — no session holds the old one then.

        The kit's own framework event handlers are registered here, once:
        roomkit cannot remove a ``kit.on`` handler, so no session adds one.
        """
        from roomkit_assistant.hooks import register_voice_events
        from roomkit_assistant.session_ending import register_session_end

        config = kit_config(settings)
        if self._kit is not None and config == self._kit_config:
            return self._kit
        if self._acp is not None and self._acp.running:
            self.loading_status.emit(
                "Waiting for coding agents before changing storage or telemetry…"
            )
            await self._acp.idle.wait()
        await self._close_kit()
        watched = registered_fds()
        kit, store = self._build_kit(kit_cls, settings)
        # The kit outlives this session: what it watches is not the session's
        # for the end-of-session FD pass to remove.
        self._fds_before_session |= registered_fds() - watched
        self._kit, self._kit_config, self._kit_store = kit, config, store
        register_voice_events(kit, self)
        register_session_end(kit, self)
        return kit

    async def cancel_project_tasks(self, room: str) -> None:
        if self._acp is not None:
            for task in self._acp.tasks_in(room):
                await self._kit.cancel_task(task)
            self._acp.finished_models.pop(room, None)

    async def _close_kit(self) -> None:
        """Close the app's kit: when the app quits, or before one built from
        other settings.  No session is attached to it then."""
        kit, self._kit = self._kit, None
        self._acp = None
        self._kit_config = self._kit_store = None
        if kit is None:
            return
        try:
            logger.info("Closing roomkit …")
            await kit.close()
            logger.info("roomkit closed")
        except Exception:
            logger.exception("kit.close() failed")

    def _enter_active(self) -> None:
        """Hand the session to the UI — unless stop() took the start over.

        stop() cancels the start task, so the start never gets here; this
        holds if some awaited step swallowed that cancellation.
        """
        if self._state != EngineState.CONNECTING:
            raise asyncio.CancelledError("the session start was stopped")
        self._set_state(EngineState.ACTIVE)
        if self._desktop_context is not None and not self.in_call:
            self._desktop_context.start(self)

    async def _fail_start(
        self, message: str, *, missing: str = "", key_missing: bool = False
    ) -> None:
        """Tear a failed start down, then report it.

        STOPPING holds through the teardown: nothing — Start, Reset, the wake
        word — can open another session, or run a second teardown, while this
        one's resources are still being released.  ERROR only once they are.
        A start that needed a backend this install lacks (*missing*, a
        feature key) is reported as such: what is missing, not an error.
        So is one whose provider has no key yet (*key_missing*).
        """
        self._set_state(EngineState.STOPPING)
        try:
            await self._cleanup()
        except Exception:
            logger.exception("Error during the cleanup of a failed start")
        self._set_state(EngineState.ERROR)
        if missing:
            self.component_missing.emit(missing, message)
        elif key_missing:
            self.key_missing.emit(message)
        else:
            self.error_occurred.emit(message)

    async def _cancel_start(self) -> None:
        """Cancel a session start still in flight; return once it has unwound."""
        task = self._start_task
        if task is None or task.done() or task is asyncio.current_task():
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def _setup_tools(
        self, settings: dict, *, session_builtins: list[dict] | None = None
    ) -> ToolSet:
        """Connect MCP servers, probe CLI tools, and group both with the built-ins.

        *session_builtins* are built-ins only this session serves (the
        engine handles them), declared before MCP tools claim their names.
        What the servers published on using their tools comes with them.
        The app tools the user turned off (Integrations → Tools) are left out:
        none is built, and the engine refuses a call to one.
        """
        cli_tools = await self._setup_cli_tools(settings)
        mcp_tools = await self._setup_mcp_tools(settings)
        off = disabled_tools(settings)
        self._disabled_tools = off
        builtin = list(BUILTIN_TOOLS) + desktop_tools() + list(session_builtins or [])
        if self._desktop_context is not None and self._desktop_context.realtime:
            builtin.append(dict(desktop_context.TOOL))
        if acp_projects(settings) or (self._acp and self._acp.models_in(self._room_id)):
            builtin.append(MODEL_TOOL)
        # Declared only when a persistent store will actually answer it — a
        # dead tool in the declaration teaches the model to call into a void.
        from roomkit_assistant.memory import RECALL_TOOL, memory_active

        if memory_active(settings):
            builtin.append(dict(RECALL_TOOL))
        if "generate_image" not in off and self._open_image_studio(settings):
            builtin.append(dict(GENERATE_IMAGE_TOOL))
        builtin += await self._open_file_and_web_tools(settings, off)
        # An MCP tool named like an app tool is dropped even when the user
        # turned that tool off: the name stays the app's.
        mcp_tools, dropped = reachable_mcp_tools(builtin, cli_tools, mcp_tools)
        if dropped:
            self.mcp_status.emit(
                f"MCP tools not offered (name taken or invalid): {', '.join(dropped)}"
            )
        builtin = [tool for tool in builtin if tool["name"] not in off]
        instructions: dict[str, str] = {}
        servers: dict[str, str] = {}
        if self._mcp is not None:
            instructions = self._mcp.instructions()
            servers = {t["name"]: self._mcp.get_tool_server(t["name"]) or "" for t in mcp_tools}
        return ToolSet(
            builtin=builtin,
            cli=cli_tools,
            mcp=mcp_tools,
            instructions=instructions,
            servers=servers,
        )

    async def _open_file_and_web_tools(self, settings: dict, off: frozenset[str]) -> list[dict]:
        """The file tools on the chosen folders and the web tools, those the
        user left on.  A search that cannot run (no key) is left out and the
        chat says why; the page reader stays."""
        wanted = frozenset(FILE_TOOL_NAMES + WEB_TOOL_NAMES) - off
        declared: list[dict] = []
        try:
            self._files = await FileTools.create(settings, wanted)
        except Exception:
            logger.exception("File tools not declared")
            self._files = None
        if self._files is not None:
            declared += self._files.definitions
        try:
            self._web, missing = WebTools.create(settings, wanted)
        except Exception:
            logger.exception("Web tools not declared")
            self._web, missing = None, ""
        if missing:
            self.session_notice.emit(f"The assistant cannot search the web: {missing}")
        if self._web is not None:
            declared += self._web.definitions
        return declared

    def _open_image_studio(self, settings: dict) -> bool:
        """The provider generate_image draws with, as the Images tab sets it.

        One that cannot run (not installed, no key) leaves the session without
        the tool, and the chat says why: a dead tool in the declaration
        teaches the model to call into a void.
        """
        if not images_requested(settings):
            return False
        try:
            self._images = create_image_studio(settings)
        except Exception as exc:
            logger.warning("Image generation unavailable: %s", exc)
            self.session_notice.emit(f"The assistant cannot draw images: {exc}")
            return False
        logger.info("Image generation: %s (%s)", self._images.provider_name, self._images.model)
        return True

    async def _setup_cli_tools(self, settings: dict) -> list[dict]:
        """Build tools for each declared CLI binary."""
        declared = enabled_cli_tools(settings.get("cli_tools", "[]"))
        if not declared:
            return []
        self.loading_status.emit("Reading CLI tools…")
        self._cli = CliToolManager(declared)
        await self._cli.probe_all()
        if self._cli.failed_tools:
            # A declared tool that never reaches the model must say so — a log
            # line alone reads as "it worked" from the chat.
            failed = ", ".join(self._cli.failed_tools)
            self.mcp_status.emit(f"CLI tools unavailable: {failed}")
        return self._cli.get_tools()

    async def _setup_mcp_tools(self, settings: dict) -> list[dict]:
        """Connect MCP servers and return the tools they expose."""
        mcp_servers = enabled_mcp_servers(settings.get("mcp_servers", "[]"))
        if not mcp_servers:
            return []

        self._mcp = await self._standby.take(mcp_servers)
        if self._mcp is None:
            self._mcp = MCPManager(mcp_servers)
            await self._mcp.connect_all()
        discovered = self._mcp.get_tools()

        if self._mcp.failed_servers:
            self.mcp_status.emit(f"MCP failed: {self._mcp.describe_failures()}")

        if discovered:
            names = ", ".join(t["name"] for t in discovered)
            logger.info("MCP tools: %s", names)

        # MCP connection failures (especially aborts) leak anyio
        # CancelScope timers that spin at 0ms → 100% CPU.
        # Clean immediately + delayed pass for timers that re-create
        # themselves via call_soon.
        cleanup_stale_fds(timers_only=True)
        asyncio.get_running_loop().call_later(0.5, lambda: cleanup_stale_fds(timers_only=True))

        return discovered

    async def stop(self) -> None:
        cancelling_reply = self._cancelling_text_response
        if (
            self._state
            not in (
                EngineState.ACTIVE,
                EngineState.CONNECTING,
                EngineState.ERROR,
                EngineState.READY,
            )
            and not cancelling_reply
        ):
            self._start_waiting = False
            return
        self._cancelling_text_response = False
        # Guard re-entrancy immediately — before any await — so a second
        # call (e.g. a session that ends by itself + user click) is rejected.
        self._set_state(EngineState.STOPPING)
        try:
            # A start still connecting is stopped where it waits, and the
            # teardown runs once it has unwound, never alongside it.
            await self._cancel_start()
            await self._cleanup()
        except Exception:
            logger.exception("Error during stop")
        finally:
            self._attitude = ""
            self._attitude_name = ""
            self._log_handler.reset()
            self._set_state(EngineState.IDLE)

    async def _close_unowned_backends(self) -> None:
        """Close the audio backends no channel on the kit took over.

        A stop while the session is still being built (MCP servers
        connecting, models loading) lands before its voice channel is on the
        kit — and that channel's close is what otherwise closes the backend
        and its AEC.
        """
        for backend in (self._transport, self._backend):
            if backend is None:
                continue
            try:
                await backend.close()
            except Exception:
                logger.exception("cleanup: closing an unowned audio backend failed")

    async def _cleanup(self) -> None:
        """Tear the session down, in the order the fixes below depend on."""
        self._watchdog.stop()
        self._skill_approvals.cancel_all()  # closes a question still open
        self._spk_timer.stop()
        self._spk_rms_queue.clear()
        await self._cancel_cleanup_monitor()
        await self._cancel_owned_tasks()
        self._pending_tool_calls = 0
        self._background_tasks = 0
        await self._end_voice_session()
        gc.unfreeze()  # the audio is over: see spare_audio_from_gc
        await self._close_session_models()
        await self._detach_session()
        await self._close_vc_agent()
        await self._close_ai_provider()
        await self._close_image_studio()
        # Remove the voice error log handler to prevent handler accumulation.
        logging.getLogger("roomkit.voice").removeHandler(self._log_handler)
        await self._close_tool_sources()
        # Skip close for cached diarization (extractor survives)
        if self._diarization is not None and "diarization" not in self._cached_models:
            try:
                self._diarization.close()
            except Exception:
                logger.debug("cleanup: diarization close failed", exc_info=True)
        self._forget_session()
        await self._finalize_event_loop()

    async def _cancel_cleanup_monitor(self) -> None:
        """Cancel a post_cleanup_monitor still running from the last session."""
        if self._cleanup_monitor_task is None:
            return
        self._cleanup_monitor_task.cancel()
        try:
            await self._cleanup_monitor_task
        except (asyncio.CancelledError, Exception):
            pass
        self._cleanup_monitor_task = None

    async def _end_voice_session(self) -> None:
        """Stop the mic and end the session: the backend in voice-channel
        mode, the channel in realtime mode."""
        if self._backend and self._session:
            try:
                logger.info("cleanup: disconnecting voice channel backend …")
                await self._backend.stop_listening(self._session)
                await self._backend.disconnect(self._session)
                logger.info("cleanup: backend disconnected")
            except Exception:
                logger.exception("cleanup: backend disconnect failed")
        elif self._channel and self._session and not self._backend:
            try:
                logger.info("cleanup: ending voice session …")
                await self._channel.end_session(self._session)
                logger.info("cleanup: voice session ended")
            except Exception:
                logger.exception("cleanup: end_session failed")

    async def _detach_session(self) -> None:
        """Take the session off the app's kit, which stays open
        (``session_kit``): its sources, its channels — closed, their in-flight
        turns and streams with them, and VoiceChannel.close() closes the
        backend (close_providers only gates STT/TTS) —, its background tasks
        and its hooks.  A stop before the session's voice channel was on the
        kit closes the audio backends directly."""
        session, self._session_kit = self._session_kit, None
        if session is None or not session.owns("voice"):
            await self._close_unowned_backends()
        if session is not None:
            logger.info("cleanup: taking the session off roomkit …")
            await session.detach()
            logger.info("cleanup: session taken off roomkit")

    async def _close_vc_agent(self) -> None:
        """Close the speak policy's classifier: roomkit leaves it open, and
        the channel that asked it is closed by now."""
        if self._vc_agent is not None:
            await self._vc_agent.close()

    async def _close_ai_provider(self) -> None:
        """Close the conversation's LLM provider.  Since roomkit 0.115 an
        AIChannel leaves the provider it was handed open (RFC §6.4); this runs
        after the session's channels closed, ending the turns that use it,
        and after the agent parts that ask it too (classifier, thinker)."""
        provider, self._ai_provider = self._ai_provider, None
        if provider is None:
            return
        try:
            await provider.close()
        except Exception:
            logger.exception("cleanup: closing the LLM provider failed")

    async def _close_image_studio(self) -> None:
        """Close the image provider's client; the session's tool goes with it."""
        if self._images is not None:
            await self._images.close()
            self._images = None

    async def _close_tool_sources(self) -> None:
        """Disconnect the MCP servers and kill any CLI tool still running."""
        if self._mcp:
            try:
                logger.info("cleanup: closing MCP …")
                await self._mcp.close_all()
                logger.info("cleanup: MCP closed")
            except Exception:
                logger.exception("cleanup: mcp.close_all() failed")
        if self._cli:
            # closeEvent fires stop() without awaiting it, so a child mid-call
            # would otherwise outlive the app.
            try:
                self._cli.terminate_all()
            except Exception:
                logger.exception("cleanup: cli.terminate_all() failed")

    def _forget_session(self) -> None:
        """Drop every reference the session held.

        ``self._attitude`` is kept across reconnects; stop() clears it when
        the user explicitly ends the session.
        """
        self._channel = None
        self._files = None
        self._web = None
        self._disabled_tools = frozenset()
        self._live_images_reason = ""
        self._text_ready = False
        self._text_images = ()
        self._resume_image_entries = []
        self._ai_channel = None
        self._ai_provider = None
        self._vc_agent = None
        self._session = None
        self._session_kit = None  # the kit itself stays, for the next session
        self._transport = None
        self._backend = None
        self._call_apps = []
        self._stt = None
        self._tts = None
        self._mcp = None
        self._cli = None
        self._diarization = None
        self._primary_speaker_mode = False
        self._primary_speaker_name = ""
        self._speakers = None
        self._partial_buffers.clear()
        self._base_system_prompt = ""
        self._memory_recap = ""
        self._resume_context = ""

    async def _finalize_event_loop(self) -> None:
        """Let cancelled tasks finish, then clear what MCP/anyio left behind.

        Closing the session's channels cancels VoiceChannel's scheduled tasks,
        but they need event-loop iterations to actually finalize (receive
        CancelledError).
        Yield first, so cleanup_stale_fds() does not kill the timer handles
        those tasks need — they would stay stuck "cancelling" forever and
        accumulate across sessions.  Only FDs the session registered go: the
        app's own were there before it.
        """
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        keep = self._fds_before_session
        if self._acp is not None:
            keep = keep | self._acp.fds
        cleanup_stale_fds(keep=keep)
        # The orphaned anyio timers may only appear after the current
        # event-loop iteration completes (they re-create themselves via
        # call_soon).  A delayed second pass catches them without
        # interfering with ongoing task finalization.
        generation = self._session_generation

        def finish_cleanup() -> None:
            # A typed reply can be followed immediately by another request,
            # whose timers are its own to handle.
            if self._session_generation == generation and self.state in (
                EngineState.IDLE,
                EngineState.ERROR,
            ):
                # Timers only: a socket opened since the pass above is the app's.
                cleanup_stale_fds(timers_only=True)
                self.keep_ready(self._standby_settings)

        asyncio.get_running_loop().call_later(0.1, finish_cleanup)
        # Monitor CPU after cleanup to verify the fix worked
        self._cleanup_monitor_task = self._create_owned_task(
            post_cleanup_monitor(),
            name="post_cleanup_monitor",
        )
