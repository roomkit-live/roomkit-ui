"""Join a call: a session hears the call and speaks into roomkit microphone.

The Apple silicon install includes the roomkit-devices backend. RoomKit Microphone's
system driver is installed separately. Device imports stay lazy on every platform.

The setting (``join_call``) turns the feature on; then nothing is to pick or switch. The
call is whichever app records from roomkit microphone (the user picks it as the microphone in
the call): a session started meanwhile joins it, any other is a conversation here as usual.
Voice Channel takes that app and the user's microphone as separate inputs when the backend
supports it. Realtime takes a mix. The assistant speaks into roomkit
microphone and the session's output (the user hears it too). The user's voice reaches the
call through ``CallRelay``, open while a call records from roomkit microphone, session or
not; roomkit microphone carries the sum of both. In headphones the microphone never hears
the assistant, so the session runs without echo cancellation.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from platform import mac_ver
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from roomkit_assistant.live_playback import LivePlayback

logger = logging.getLogger(__name__)


def join_call(settings: dict) -> bool:
    """Whether sessions join the call that records from roomkit microphone, when one does."""
    return bool(settings.get("join_call"))


def unavailable_reason() -> str | None:
    """Why a call cannot be joined on this install, ``None`` when it can."""
    version, _, machine = mac_ver()
    if machine != "arm64" or not version or tuple(map(int, version.split(".")[:2])) < (14, 2):
        return "Joining a call requires an Apple silicon Mac running macOS 14.2 or later."
    try:
        import roomkit_devices as rd
    except ImportError:
        return (
            "Joining a call needs roomkit-devices. Reinstall roomkit assistant, "
            "or run uv sync from an assistant checkout."
        )
    if not rd.virtual_microphone_installed():
        return (
            "To install RoomKit Microphone, download Source code from "
            "github.com/roomkit-live/roomkit-devices/releases/tag/v0.2.0 and run "
            "./scripts/driver.sh install in the extracted folder."
        )
    return None


def virtual_microphone_name() -> str | None:
    """roomkit microphone's name, as roomkit-devices reads it from the device; ``None``
    without roomkit-devices or its driver. The assistant speaks into it: a call's microphone,
    never the app's own."""
    try:
        import roomkit_devices as rd

        name = rd.virtual_microphone_name()
    except Exception:
        logger.debug("roomkit microphone's name is unknown", exc_info=True)
        return None
    return str(name) if name else None


def call_apps() -> list[tuple[str, str]]:
    """``(bundle ID, name)`` of the apps recording from roomkit microphone now, one per app.

    A process working for an app counts as that app: Chrome records through its audio
    helper, and the capture of ``com.google.Chrome`` takes its helpers. Empty without
    roomkit-devices or its driver.
    """
    try:
        import roomkit_devices as rd

        recording = rd.list_virtual_microphone_apps()
        processes = rd.list_audio_apps()
    except Exception:
        logger.debug("The apps recording from roomkit microphone are unknown", exc_info=True)
        return []
    names = {p.bundle_id: p.name for p in processes if p.bundle_id and p.name}
    apps: dict[str, str] = {}
    for process in recording:
        bundle = process.app_bundle_id or process.bundle_id
        if bundle:
            apps[bundle] = names.get(bundle) or bundle.rsplit(".", 1)[-1]
    return sorted(apps.items(), key=lambda item: item[1].lower())


def in_call() -> bool:
    """Whether an app records from roomkit microphone now: cheap enough to poll."""
    try:
        import roomkit_devices as rd

        return bool(rd.list_virtual_microphone_apps())
    except Exception:
        logger.debug("Whether a call is on is unknown", exc_info=True)
        return False


def find_call(settings: dict) -> list[tuple[str, str]]:
    """The call a session joins (``call_apps``). Empty, for a conversation here, when joining
    calls is off or unavailable, or no call records from roomkit microphone. Raises when a
    call is on but macOS will not let the app hear it: the user is in that call."""
    if not join_call(settings):
        return []
    reason = unavailable_reason()
    if reason is not None:
        logger.warning("Join a call is on, but unavailable: %s", reason)
        return []
    apps = call_apps()
    if apps:
        import roomkit_devices as rd

        if rd.audio_capture_permission() == "denied":
            raise RuntimeError(
                "macOS refuses this app the system audio: allow it in System Settings → "
                "Privacy & Security → Screen & System Audio Recording, then restart it."
            )
    return apps


def build_call_backend(
    settings: dict,
    apps: list[tuple[str, str]],
    *,
    relayed: bool,
    input_sample_rate: int,
    output_sample_rate: int,
    block_duration_ms: int,
    source: Any = None,
    pause_on_playback: bool = False,
    playback: LivePlayback | None = None,
) -> Any:
    """The session's backend for the call in *apps* (``find_call``).

    *relayed*: ``CallRelay`` carries the user's voice already; otherwise the backend relays
    it for the session. The user hears the assistant on the session's output too.
    """
    from roomkit_devices.call import CallAudioBackend

    backend: Callable[..., CallAudioBackend] = CallAudioBackend
    options: dict = {}
    if playback is not None:
        from roomkit_assistant.live_call import LiveCallBackend

        backend = LiveCallBackend
        options = {"playback": playback, "pause_on_playback": pause_on_playback}
    elif pause_on_playback:
        from dataclasses import replace

        from roomkit.voice import AudioFrame, AudioReceivedCallback, VoiceSession

        class PausedDuringPlayback(CallAudioBackend):
            def on_audio_received(self, callback: AudioReceivedCallback) -> None:
                def receive(session: VoiceSession, frame: AudioFrame) -> None:
                    # Silence only the mix sent to the assistant. Keep the audio
                    # clock running and the person's relay to the call independent.
                    if self.is_playing(session):
                        frame = replace(frame, data=bytes(len(frame.data)))
                    callback(session, frame)

                super().on_audio_received(receive)

        backend = PausedDuringPlayback
    output = settings.get("output_device")
    return backend(
        app_bundle_ids=[bundle for bundle, _ in apps],
        input_sample_rate=input_sample_rate,
        output_sample_rate=output_sample_rate,
        block_duration_ms=block_duration_ms,
        input_device=settings.get("input_device"),
        mic_source=source,
        passthrough=False if relayed else relayed_microphone(settings),
        monitor=True if output is None else output,
        **options,
    )


def relayed_microphone(settings: dict) -> str | bool:
    """The microphone the call hears the user on, as ``VirtualMicrophone(passthrough=)``
    takes it: the one chosen in Settings, by its uid; ``True``, the system's default input,
    when none is chosen or the chosen one is gone."""
    device = settings.get("input_device")
    if device is None:
        return True
    try:
        import roomkit_devices as rd
        import sounddevice as sd

        name = sd.query_devices(device)["name"]
        return next((d.uid for d in rd.list_input_devices() if d.name == name), True)
    except Exception:
        logger.warning("The chosen microphone is unknown: the call hears the default one")
        logger.debug("Input device %r", device, exc_info=True)
        return True


def call_notice(apps: list[tuple[str, str]], *, transcription_only: bool = False) -> str:
    """What the chat says when a session joins the call."""
    names = ", ".join(name for _, name in apps)
    if transcription_only:
        return (
            f"Joined the call in {names}. Call audio goes to the transcript. "
            "The assistant responds to voice turns from the local microphone. "
            "A combined input is transcribed in full and kept out of the language model."
        )
    return (
        f"Joined the call in {names}: the assistant hears it and you, and speaks into it; "
        "you hear it here too. Wear headphones: on speakers, the call hears it twice."
    )


def input_source(engine: Any, session: Any) -> str:
    """The physical route of this transcript. Older call backends delivered one mix."""
    metadata = getattr(session, "metadata", None) or {}
    source = metadata.get("audio_source")
    if source in ("local_microphone", "application_output", "mixed"):
        return str(source)
    if source is not None:
        return "unknown"
    if not getattr(engine, "_call_apps", None):
        return "local_microphone"
    return "unknown"


def register_call_routes(kit: Any, engine: Any) -> None:
    """Keep the capture source with the stored words, including after a speaker is named."""
    from roomkit import HookResult
    from roomkit.models import EventType, HookTrigger

    @kit.hook(HookTrigger.BEFORE_BROADCAST, event_types={EventType.MESSAGE})
    async def _call_audio_route(event, context):
        meta = event.metadata
        if event.source.channel_id != "voice" or meta.get("source") not in (
            "voice",
            "realtime_voice",
        ):
            return HookResult.allow()
        backend = engine._backend or engine._transport
        session = backend.get_session(meta.get("voice_session_id", "")) if backend else None
        outbound = meta.get("role") == "assistant"
        if meta.get("source") == "realtime_voice":
            source = "assistant" if outbound else "mixed"
        else:
            source = input_source(engine, session)
        route = {"audio_source": source, "audio_direction": "outbound" if outbound else "inbound"}
        if source in ("mixed", "application_output"):
            route["app_bundle_ids"] = [bundle for bundle, _ in engine._call_apps]
        return HookResult.modify(event.model_copy(update={"metadata": {**meta, **route}}))


class CallRelay:
    """The user's voice in the call: open while joining calls is on and a call records from
    roomkit microphone, session or not; closed otherwise, so the microphone is not held.

    roomkit microphone carries only what is played into it: without this relay, the call
    loses the user whenever no session runs. A session's own roomkit microphone (the
    assistant's voice) adds to it. Muted, the call stops hearing the user, and still hears
    the assistant. The owner calls ``poll`` every second or so.
    """

    def __init__(self) -> None:
        self._microphone: Any = None
        self._enabled = False
        self._input_device: Any = None
        self._failure = ""  # why the last try did not open, said once per reason

    @property
    def running(self) -> bool:
        return self._microphone is not None

    def apply(self, settings: dict) -> None:
        """Turn the relay on or off as *settings* say; ``poll`` opens it once a call is on."""
        self._enabled = join_call(settings) and unavailable_reason() is None
        device = settings.get("input_device")
        if not self._enabled or device != self._input_device:
            self.close()  # another microphone: poll opens the relay on it
        self._input_device = device
        self._failure = ""
        self.poll()

    def poll(self) -> None:
        """Open the relay while a call records from roomkit microphone, close it after."""
        if not self._enabled:
            return
        call = in_call()
        if call and self._microphone is None:
            self._open()
        elif not call and self._microphone is not None:
            logger.info("The call left roomkit microphone: your microphone is released")
            self.close()

    def _open(self) -> None:
        import roomkit_devices as rd

        source = relayed_microphone({"input_device": self._input_device})
        microphone = rd.VirtualMicrophone(passthrough=source)
        try:
            microphone.start()
        except Exception as exc:
            # Tried again at each poll, every second of the call: said once.
            if str(exc) != self._failure:
                self._failure = str(exc)
                logger.warning("Your microphone is not relayed into the call", exc_info=True)
            return
        self._failure = ""
        self._microphone = microphone
        logger.info("Relaying %s into roomkit microphone", microphone.passthrough_device)

    def set_muted(self, muted: bool) -> None:
        if self._microphone is not None:
            self._microphone.passthrough_muted = muted

    @property
    def muted(self) -> bool:
        return self._microphone is not None and bool(self._microphone.passthrough_muted)

    def close(self) -> None:
        microphone, self._microphone = self._microphone, None
        if microphone is not None:
            microphone.stop()
