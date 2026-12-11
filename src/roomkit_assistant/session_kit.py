"""What one session attaches to the app's kit, and takes off at its end.

The app runs one roomkit kit for its lifetime (``Engine._kit``: built at the
first session over the conversation store, closed when the app quits), which
is roomkit's own model: a room per conversation, and each session attaching
its channels, hooks and sources to its room on start and removing them on end.
:class:`SessionKit` is the kit as one session uses it: every registration goes
through it and is noted, and :meth:`SessionKit.detach` takes each one off, in
the order the kit needs, leaving the kit open for the next session:

1. the sources (no event reaches the room from them any more);
2. the channels, unregistered: nothing is routed to them, and the tools set up
   for an agent (``work_in_background``) go with its id;
3. the background tasks started from the session, cancelled: they end with it;
4. the channels, closed: an AIChannel cuts its running turns (their calls, their
   streams), a VoiceChannel its scheduled work and closes its backend, a
   RealtimeVoiceChannel ends its sessions and closes its provider and transport
   — what ``kit.close()`` did for a kit per session;
5. the hooks, by their names (``session:<function>``), last: a channel's close
   still fires them, as the kit's close did.

A second session then starts on a kit holding nothing of the first: no channel
id taken, no hook firing twice — a hook left behind would make the next
session's registration of its name fail, never fire twice silently.

Framework event handlers (``kit.on``) are no session's: roomkit cannot remove
one. The few the app needs are the kit's own, registered once when it is built
(``hooks.register_voice_events``, ``session_ending.register_session_end``),
each reading the session it concerns.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from roomkit_assistant.acp_agents import ACPAgents

from roomkit.models import HookExecution, HookTrigger

logger = logging.getLogger(__name__)

HOOK_PREFIX = "session:"
"""What every hook a session registers is named with: no other hook has it."""


class SessionKit:
    """The app's kit as one session uses it, and what that session attached.

    Passed where the session's code takes a kit (the hooks' registrations, the
    Voice Channel agent's background setup); reads and room calls go to
    :attr:`kit` itself.
    """

    def __init__(self, kit: Any) -> None:
        self.kit = kit
        self._channels: dict[str, Any] = {}  # by id, in registration order
        self._hooks: list[str] = []
        self._sources: list[str] = []
        self._tasks: set[str] = set()
        self._background_workers: set[str] = set()
        self.acp: ACPAgents | None = None
        self.projects: list[tuple[str, str]] = []
        self.acp_tools: list[dict] = []
        self._delegator: tuple[str, str] | None = None
        self._detached = False

    @property
    def detached(self) -> bool:
        """Whether the session ended: nothing is attached through it any more."""
        return self._detached

    @property
    def store(self) -> Any:
        return self.kit.store

    def owns(self, channel_id: str) -> bool:
        """Whether the session's channel *channel_id* is on the kit: its
        close is then what closes the backend or transport it was built with."""
        return channel_id in self._channels

    # -- what a session attaches ----------------------------------------------

    def register_channel(self, channel: Any) -> None:
        self._refuse_once_detached()
        self.kit.register_channel(channel)
        self._channels[channel.channel_id] = channel

    def setup_background(self, agent: Any, **options: Any) -> None:
        """roomkit's ``setup_background`` for an agent of this session: its
        unregistering takes the tool off again (roomkit forgets the tools set
        up for an id), and the tasks it starts end with the session."""
        agent_id = agent if isinstance(agent, str) else agent.channel_id
        if agent_id not in self._channels:
            raise ValueError(f"{agent_id!r} is not a channel of this session")
        self.kit.setup_background(agent, **options)
        if not self._background_workers:
            self._track_tasks()
        self._background_workers.add(options.get("worker") or agent_id)

    def setup_acp(self, channel: Any, room: str, *, realtime: bool = False) -> None:
        if self.acp is None:
            return
        self._delegator = room, channel.channel_id
        if not self.projects and not self.acp.tasks_in(room):
            return
        from roomkit.tasks import CancelTaskTool, TaskStatusTool

        self.acp_tools = [TaskStatusTool(self.kit).definition, CancelTaskTool(self.kit).definition]
        if self.projects:
            self.acp_tools.insert(
                0, self.acp.wire(channel, room, self.projects, realtime=realtime)
            )
        if not realtime:
            self.kit.setup_task_tools(channel)

    def hook(
        self,
        trigger: HookTrigger,
        execution: HookExecution = HookExecution.SYNC,
        *,
        name: str = "",
        **options: Any,
    ) -> Callable[..., Any]:
        """``kit.hook`` for this session: the hook is named ``session:`` and
        *name* (its function's name when none), and removed at its end. Two
        of one session under one name raise roomkit's ``ValueError``."""

        def decorator(fn: Any) -> Any:
            self._refuse_once_detached()
            hook_name = HOOK_PREFIX + (name or fn.__name__.lstrip("_"))
            self.kit.hook(trigger, execution, name=hook_name, **options)(fn)
            self._hooks.append(hook_name)
            return fn

        return decorator

    async def attach_source(self, channel_id: str, source: Any, **options: Any) -> None:
        self._refuse_once_detached()
        self._sources.append(channel_id)
        await self.kit.attach_source(channel_id, source, **options)
        if self._detached:  # the session ended while the source attached
            await self._detach_source(channel_id)

    async def add_member(self, *args: Any, **kwargs: Any) -> Any:
        return await self.kit.add_member(*args, **kwargs)

    async def remove_member(self, *args: Any, **kwargs: Any) -> Any:
        return await self.kit.remove_member(*args, **kwargs)

    # -- taking it off ----------------------------------------------------------

    async def drop_channel(self, channel_id: str) -> None:
        """Take one channel off the kit and close it (a realtime attempt the
        provider refused: its provider and transport close with it)."""
        channel = self._channels.pop(channel_id, None)
        if channel is None:
            return
        self._unregister(channel_id)
        await _close(channel_id, channel)

    async def detach(self) -> None:
        """Take off everything the session attached (see the module), once."""
        if self._detached:
            return
        self._detached = True
        if self._delegator is not None:
            # The next conversation may use the same "ai"/"voice" channel id.
            # RoomKit relays only while it is still bound in the original room.
            room, agent = self._delegator
            try:
                if await self.kit.store.get_binding(room, agent) is not None:
                    await self.kit.detach_channel(room, agent)
            except Exception:
                logger.exception(
                    "cleanup: releasing delegation binding %s in %s failed", agent, room
                )
                # Without releasing the binding, a later session reusing the
                # channel id could receive this room's hand-back.
                if self.acp is not None:
                    self._tasks.update(self.acp.tasks_in(room))
        for channel_id in reversed(self._sources):
            await self._detach_source(channel_id)
        self._sources.clear()
        channels = list(reversed(self._channels.items()))
        self._channels.clear()
        for channel_id, _channel in channels:
            self._unregister(channel_id)
        await self._cancel_tasks()
        for channel_id, channel in channels:
            await _close(channel_id, channel)
        await self._cancel_tasks()  # one a closing turn started meanwhile
        for name in reversed(self._hooks):
            self._remove_hook(name)
        self._hooks.clear()

    # -- internals --------------------------------------------------------------

    def _refuse_once_detached(self) -> None:
        if self._detached:
            raise RuntimeError("The session has ended: nothing is attached to the kit for it")

    def _track_tasks(self) -> None:
        """Note the background tasks started while the session is on the kit,
        to cancel them at its end: roomkit lists a room's running tasks to a
        turn (``TurnHost.room_tasks``), not to its host."""

        @self.hook(HookTrigger.ON_TASK_DELEGATED, HookExecution.ASYNC)
        async def _task_delegated(event: Any, _context: Any) -> None:
            meta = event.metadata
            if meta.get("agent_id") in self._background_workers and (
                task_id := meta.get("task_id")
            ):
                self._tasks.add(str(task_id))

        @self.hook(HookTrigger.ON_TASK_COMPLETED, HookExecution.ASYNC)
        async def _task_completed(event: Any, _context: Any) -> None:
            if task_id := (getattr(event, "metadata", None) or {}).get("task_id"):
                self._tasks.discard(str(task_id))

    async def _cancel_tasks(self) -> None:
        for task_id in list(self._tasks):
            self._tasks.discard(task_id)
            try:
                await self.kit.cancel_task(task_id)
            except Exception:
                logger.exception("cleanup: cancelling background task %s failed", task_id)

    async def _detach_source(self, channel_id: str) -> None:
        try:
            await self.kit.detach_source(channel_id)
        except Exception:
            logger.exception("cleanup: detaching source %r failed", channel_id)

    def _unregister(self, channel_id: str) -> None:
        try:
            self.kit.unregister_channel(channel_id)
        except Exception:
            logger.exception("cleanup: unregistering channel %r failed", channel_id)

    def _remove_hook(self, name: str) -> None:
        try:
            if not self.kit.hook_engine.remove_global_hook(name):
                logger.debug("cleanup: hook %r was not registered", name)
        except Exception:
            logger.exception("cleanup: removing hook %r failed", name)


async def _close(channel_id: str, channel: Any) -> None:
    try:
        await channel.close()
    except Exception:
        logger.exception("cleanup: closing channel %r failed", channel_id)
