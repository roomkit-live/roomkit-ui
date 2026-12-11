"""A voice session that ends by itself: what roomkit is told, and what follows.

A session the wake phrase opened has no natural end: the user walks away, the
provider connection stays billed and the microphone stays live.  roomkit's voice
channels end it after a silence, which they never count while the assistant
speaks, nor while a tool or a background task runs.  The app then returns to idle
and back to listening for the wake phrase.

A session the user started (the button, a shortcut) is theirs to end: no silence
ends it.  Either kind still ends when the assistant is asked to hang up.

Distinct from :mod:`roomkit_assistant.watchdog`, which looks for *unanswered speech*
(the user talked, the model didn't react) and nudges the provider.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from roomkit.voice import SessionEnding

logger = logging.getLogger(__name__)

# A shorter delay would cut the user off mid-thought: it is raised, not refused.
_MIN_QUIET_SECONDS = 5.0


def quiet_seconds(settings: dict) -> float | None:
    """The silence that ends a session, None when the user turned it off."""
    if not settings.get("idle_hangup_enabled"):
        return None
    return max(_MIN_QUIET_SECONDS, float(settings.get("idle_hangup_seconds") or 15))


def session_ending(settings: dict, *, by_wake_word: bool) -> SessionEnding | None:
    """What the session's voice channel is told: the wake word's quiet period
    for a session the wake phrase opened, nothing for one the user started."""
    from roomkit.voice import SessionEnding

    quiet = quiet_seconds(settings) if by_wake_word else None
    return None if quiet is None else SessionEnding(silence_seconds=quiet)


def register_session_end(kit: Any, engine: Any) -> None:
    """Close the engine's session once roomkit ended it by itself.

    A session the engine, the provider or the transport ended has no reason:
    each of them already has its own way out.  The app's kit takes this
    handler once, when it is built (``Engine._app_kit``): a ``kit.on``
    handler cannot be removed, so no session registers one.  It ends the
    session under way only, read when roomkit reports the end: an earlier
    session's end is not this one's.
    """

    last_ended = None

    @kit.on("voice_session_ended")
    async def _on_session_ended(event: Any) -> None:
        nonlocal last_ended
        reason = event.data.get("reason")
        if reason is None:
            return
        session = engine._session
        ended_id = event.data.get("session_id")
        if (
            session is None
            or not ended_id
            or ended_id
            not in (
                getattr(session, "id", None),
                (getattr(session, "metadata", None) or {}).get("application_session_id"),
            )
        ):
            return
        if session.id == last_ended:
            return
        last_ended = session.id
        logger.info("roomkit ended the session: %s", reason)
        quiet = quiet_seconds(engine._session_settings)
        if reason == "silence" and quiet is not None:
            engine.session_timed_out.emit(f"Session closed after {quiet:.0f}s without activity.")
        engine._create_owned_task(engine.stop(), name="engine_stop_session_ended")
