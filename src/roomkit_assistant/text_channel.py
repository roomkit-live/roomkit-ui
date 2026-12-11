"""Desktop delivery of a user's streamed reply and the assistant's proactive replies."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import TYPE_CHECKING, Any

from roomkit import HookResult
from roomkit.channels import WebSocketChannel
from roomkit.models import (
    ChannelBinding,
    ChannelOutput,
    EventType,
    HookTrigger,
    RoomContext,
    RoomEvent,
    TextContent,
)

if TYPE_CHECKING:
    from roomkit_assistant.session_kit import SessionKit


class DesktopTextChannel(WebSocketChannel):
    def __init__(
        self, session: SessionKit, room: str, followup: Callable[[str, str], None]
    ) -> None:
        super().__init__("text")
        self._room = room
        self._followup = followup
        self._user_event = ""

        @session.hook(
            HookTrigger.BEFORE_BROADCAST, channel_ids={"text"}, event_types={EventType.MESSAGE}
        )
        async def desktop_user_message(event: RoomEvent, _context: RoomContext) -> HookResult:
            if event.room_id == room:
                self._user_event = event.id
            return HookResult.allow()

    def _show_followup(self, event: RoomEvent) -> bool:
        # RoomKit stamps the instruction fingerprint only on the assistant's own
        # response. The private instruction and the worker's report stay off screen.
        if (
            event.room_id == self._room
            and event.source.channel_id == "ai"
            and event.type == EventType.MESSAGE
            and "instruction" in event.metadata
            and isinstance(event.content, TextContent)
        ):
            if event.content.body:
                self._followup(event.room_id, event.content.body)
            return True
        return False

    async def deliver(
        self, event: RoomEvent, binding: ChannelBinding, context: RoomContext
    ) -> ChannelOutput:
        if self._show_followup(event):
            return ChannelOutput.empty()
        return await super().deliver(event, binding, context)

    async def deliver_stream(
        self,
        text_stream: AsyncIterator[Any],
        event: RoomEvent,
        binding: ChannelBinding,
        context: RoomContext,
    ) -> ChannelOutput:
        if event.responds_to == self._user_event:
            return await super().deliver_stream(text_stream, event, binding, context)
        # A hand-back can overlap a typed reply or arrive between two turns.
        # Only its committed public text segments get their own chat entries.
        async for item in text_stream:
            if isinstance(item, RoomEvent):
                self._show_followup(item)
        return ChannelOutput.empty()
