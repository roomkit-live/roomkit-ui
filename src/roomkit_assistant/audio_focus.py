"""Other applications lowered while a Live session lasts (Settings → Audio).

roomkit's audio focus (RFC §12.13) over roomkit-devices' ``SystemDucking``. A Live session's
local transport holds it for that session (``LocalAudioBackend(audio_focus=...)``) and lets it
go when the session ends, a failed start included. The wake word holds it from the phrase until
the session it opens is live, so the music goes down as soon as the phrase is heard. Typed
turns open no transport, a joined call's backend takes no focus and dictation builds its own
backend without one: none of them lowers anything. With "Join a call" on, the wake word lowers
nothing either: the session only knows whether it joins a call once it looked for one.

One focus for the app, built at the first session that asks, with the level Settings gives,
and closed when the app quits, which brings the others back. Another level builds another
focus once nobody holds the one before. A lowering that fails (macOS refusing the app audio
capture) fails no session: the chat says why, once per reason.

The app's own voice and sounds play in this process, which is never lowered. Nothing stays
lowered if the app dies: macOS releases the tap with the process.

Needs roomkit 0.122 (its audio focus) and a roomkit-devices with ``SystemDucking``, on an
Apple silicon Mac with macOS 14.2 or later: without them the switch says what is missing.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from platform import mac_ver
from typing import Any

logger = logging.getLogger(__name__)

# The holder name the wake word requests the focus under.
WAKE_WORD = "wake-word"
DEFAULT_LEVEL_DB = -15
FADE_MS = 300
# How far the others go down, as Settings offers it.
LEVELS: tuple[tuple[str, int], ...] = (
    ("A little (−10 dB)", -10),
    ("Clearly (−15 dB)", -15),
    ("A lot (−25 dB)", -25),
)
# What the wake word reads of the saved settings: never the keyring.
SETTING_KEYS = ("lower_other_apps", "lower_other_apps_db", "join_call")

FocusFactory = Callable[[int], Any]


def enabled(settings: dict) -> bool:
    """Whether Settings asks for the other applications to be lowered."""
    return bool(settings.get("lower_other_apps"))


def level_db(settings: dict) -> int:
    """How far below their level the others play, in dB: one of ``LEVELS``."""
    value = settings.get("lower_other_apps_db", DEFAULT_LEVEL_DB)
    return value if value in dict(LEVELS).values() else DEFAULT_LEVEL_DB


def unavailable_reason() -> str | None:
    """Why the other applications cannot be lowered on this install, ``None`` when they can."""
    version, _, machine = mac_ver()
    if machine != "arm64" or not version or tuple(map(int, version.split(".")[:2])) < (14, 2):
        return "Lowering other apps requires an Apple silicon Mac running macOS 14.2 or later."
    try:
        from roomkit.voice import AudioFocus  # noqa: F401
    except ImportError:
        return "Lowering other apps needs roomkit 0.122 or later."
    try:
        from roomkit_devices.focus import SystemDucking  # noqa: F401
    except ImportError:
        return "Lowering other apps needs a roomkit-devices release with SystemDucking."
    return None


def system_focus(level: int) -> Any:
    """roomkit's audio focus over this Mac's ducking, at ``level`` dB."""
    from roomkit.voice import AudioFocus, AudioFocusConfig
    from roomkit_devices.focus import SystemDucking

    return AudioFocus(SystemDucking(), AudioFocusConfig(level_db=float(level), fade_ms=FADE_MS))


class OtherApps:
    """The app's audio focus: other applications lowered while a Live session lasts.

    Belongs to the app's event loop, as roomkit's focus does.
    """

    def __init__(
        self,
        *,
        build: FocusFactory = system_focus,
        unavailable: Callable[[], str | None] = unavailable_reason,
    ) -> None:
        self._build = build
        self._unavailable = unavailable
        self._focus: Any = None
        self._level: int | None = None
        # The focus the wake word asked for, until it lets go of it.
        self._wake_focus: Any = None
        self._tasks: set[asyncio.Future] = set()
        self._reported: set[str] = set()

    def for_session(self, settings: dict) -> Any | None:
        """The focus a Live session's local transport holds; ``None`` when Settings leaves the
        others alone or this install cannot lower them."""
        if not enabled(settings):
            return None
        reason = self._unavailable()
        if reason is not None:
            logger.info("Other applications not lowered: %s", reason)
            return None
        level = level_db(settings)
        focus = self._focus
        if focus is not None and self._level != level and not focus.holders:
            # Its level is set when it is built: another level builds another.
            self._run(focus.close())
            focus = None
        if focus is None:
            focus = self._focus = self._build(level)
            self._level = level
        return focus

    def wake_word_heard(self, settings: dict) -> None:
        """The phrase was heard and a session is starting: the others go down now, held until
        :meth:`release_wake_word`."""
        if self._wake_focus is not None or settings.get("join_call"):
            return
        focus = self.for_session(settings)
        if focus is None:
            return
        self._wake_focus = focus
        self._run(focus.request(WAKE_WORD))

    def release_wake_word(self) -> None:
        """The session the phrase opened is live (it holds the focus itself), or none opened."""
        focus, self._wake_focus = self._wake_focus, None
        if focus is not None:
            # Runs after the request it answers: tasks start in the order they were made.
            self._run(focus.abandon(WAKE_WORD))

    def failure_notice(self) -> str | None:
        """What the chat says when the others could not be lowered, once per reason."""
        error = None if self._focus is None else self._focus.error
        if not error or error in self._reported:
            return None
        self._reported.add(error)
        return f"Other apps were not lowered: {error}"

    async def close(self) -> None:
        """The app is quitting: the others come back, then the focus lets go of the system."""
        self._wake_focus = None
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        focus, self._focus = self._focus, None
        if focus is not None:
            await focus.close()

    def _run(self, work: Awaitable[Any]) -> None:
        task = asyncio.ensure_future(work)
        self._tasks.add(task)
        task.add_done_callback(self._done)

    def _done(self, task: asyncio.Future) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            logger.warning("Audio focus: %s", task.exception())
