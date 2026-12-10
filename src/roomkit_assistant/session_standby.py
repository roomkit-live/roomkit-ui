"""What a session waits for, done before it is asked for.

A wake phrase is followed by a request in the same breath: whatever the session
does before it reaches its provider is a silence the user hears.  While the
wake word is on, the MCP servers of the next session are connected ahead (about
a second for one that starts a program) and the libraries it would import are.
The voice provider is not: it opens, and bills, with the session.

A session takes the servers over and closes them as it closes its own; the next
ones are connected once it has ended.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from roomkit_assistant.cleanup import cleanup_stale_fds
from roomkit_assistant.engine_audio import build_denoiser
from roomkit_assistant.image_generation import create_image_studio, images_requested
from roomkit_assistant.mcp_config import enabled_mcp_servers
from roomkit_assistant.mcp_manager import MCPManager

logger = logging.getLogger(__name__)


@dataclass
class _Ahead:
    """Servers connected, or connecting, for a session to come."""

    servers: list[dict[str, Any]]
    mcp: MCPManager
    connecting: asyncio.Task[None]


class SessionStandby:
    """Holds the MCP servers connected for the next session."""

    def __init__(self) -> None:
        self._ahead: _Ahead | None = None
        self._loaded: set[str] = set()  # libraries imported, or being so
        self._tasks: set[asyncio.Task[None]] = set()

    def prepare(self, settings: dict) -> None:
        """Connect the servers of *settings*, unless they already are.

        One that failed is tried again: it may have been authorized since.
        """
        if "audio" not in self._loaded:
            self._loaded.add("audio")
            self._spawn(_load_audio_processing())
        if images_requested(settings) and "images" not in self._loaded:
            self._loaded.add("images")
            self._spawn(_load_image_provider(settings))
        servers = enabled_mcp_servers(settings.get("mcp_servers", "[]"))
        ahead = self._ahead
        if ahead is not None and ahead.servers == servers and not ahead.mcp.failed_servers:
            return
        self.discard()
        if servers:
            mcp = MCPManager(servers, standby=True)
            self._ahead = _Ahead(servers, mcp, self._spawn(_connect(mcp)))

    async def take(self, servers: list[dict[str, Any]]) -> MCPManager | None:
        """The servers connected ahead, from now on the caller's to close.

        None when there are none, when *servers* are others, or when one no
        longer answers: the caller connects them, which also says why.
        """
        ahead, self._ahead = self._ahead, None
        if ahead is None:
            return None
        taken = False
        try:
            if ahead.servers == servers:
                # Connecting as the session starts: its outcome is today's, a
                # failure included, and trying again would double the wait.
                just_now = not ahead.connecting.done()
                await asyncio.shield(ahead.connecting)
                taken = await ahead.mcp.leave_standby(check=not just_now)
        finally:
            if not taken:
                self._close(ahead)
        return ahead.mcp if taken else None

    def discard(self) -> None:
        """Disconnect what no session took."""
        ahead, self._ahead = self._ahead, None
        if ahead is not None:
            self._close(ahead)

    async def close(self) -> None:
        """Disconnect everything, and return once it is (the app quits)."""
        self.discard()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    def _close(self, ahead: _Ahead) -> None:
        async def close() -> None:
            await asyncio.gather(ahead.connecting, return_exceptions=True)
            await ahead.mcp.close_all()

        self._spawn(close())

    def _spawn(self, work: Any) -> asyncio.Task[None]:
        # The wake word is armed before the app's loop runs.
        task: asyncio.Task[None] = asyncio.get_event_loop().create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task


async def _connect(mcp: MCPManager) -> None:
    await mcp.connect_all()
    cleanup_stale_fds(timers_only=True)  # what a failed connection leaves spinning
    logger.info("MCP servers connected ahead of the next session")


async def _load_audio_processing() -> None:
    """Build one noise suppressor, off the Qt thread: the echo canceller is in
    the same native library."""
    try:
        await asyncio.to_thread(build_denoiser, "webrtc", 16000)
    except Exception as exc:  # the session says so
        logger.debug("Audio processing not loaded ahead: %s", exc)


async def _load_image_provider(settings: dict) -> None:
    """Build the image provider once, off the Qt thread."""
    try:
        studio = await asyncio.to_thread(create_image_studio, settings)
        await studio.close()
    except Exception as exc:  # no key, not installed: the session says so
        logger.debug("Image provider not loaded ahead: %s", exc)
