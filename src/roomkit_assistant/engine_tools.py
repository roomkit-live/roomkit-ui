"""Tool dispatch mixin for the voice engine.

Owns the unified 0.7.x ``ToolHandler`` (``async (name, arguments) -> str``)
plus the companion attitude/desktop/MCP-App call paths.  Pulled out of
``engine.py`` because these are orthogonal to session lifecycle.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from roomkit_assistant import desktop_context
from roomkit_assistant.acp_projects import acp_projects
from roomkit_assistant.builtin_tools import handle_builtin_tool
from roomkit_assistant.cleanup import cleanup_stale_fds
from roomkit_assistant.tool_events import ToolCall, ToolResult

if TYPE_CHECKING:
    from datetime import datetime

    from roomkit_assistant.cli_tools import CliToolManager
    from roomkit_assistant.mcp_manager import MCPManager

logger = logging.getLogger(__name__)

_ATTITUDE_MARKER = "\n\n# Attitude\n"


def compose_attitude_prompt(base_prompt: str, attitude_description: str) -> str:
    """Build a full system prompt by appending an ``# Attitude`` section.

    * ``attitude_description`` non-empty → append the section to ``base_prompt``.
    * ``attitude_description`` empty → return ``base_prompt`` verbatim.

    Pure function; the VC path feeds the result to ``AIChannel.set_system_prompt``
    and the realtime path to ``RealtimeVoiceChannel.reconfigure_session``.
    """
    base = base_prompt or ""
    if attitude_description:
        return f"{base}{_ATTITUDE_MARKER}{attitude_description}"
    return base


_DEFAULT_SYSTEM_PROMPT = "You are a friendly voice assistant. Be concise and helpful."


# What a tool answers: text, or text and images (roomkit's ToolResult).
ToolOutput = str | list[Any]


def _output_text(output: list[Any]) -> str:
    """The text parts of a content-part result, joined."""
    return "\n".join(str(part.text) for part in output if getattr(part, "text", None))


class ToolMixin:
    """Tool / attitude / desktop handlers for ``Engine``.

    All state (``_mcp``, ``_watchdog``, ``_images``, ``_attitude``,
    ``_ai_channel``) lives on the concrete ``Engine`` class.  The type
    annotations below are declared on the mixin so mypy can resolve
    ``self._images`` etc. from within mixin methods without
    bouncing through a cross-class ``has-type`` error.
    """

    # Type declarations (attributes are assigned on the concrete Engine)
    _mcp: MCPManager | None
    _cli: CliToolManager | None
    _watchdog: Any
    _pending_tool_calls: int
    _images: Any
    _attitude: str
    _attitude_name: str
    _base_system_prompt: str
    _room_id: str
    _session_since: datetime
    _resume_context: str
    _memory_recap: str
    _session_settings: dict
    _desktop_context: desktop_context.DesktopContext | None
    _ai_channel: Any
    _channel: Any
    _session: Any

    def _compose_session_prompt(self, settings: dict, *, voice_note: str = "") -> str:
        """The session's system prompt: the user's, plus the attitude section.

        The user's base prompt is kept apart so set_attitude can rebuild the
        full prompt mid-session (AIChannel.set_system_prompt in the voice
        channel, reconfigure_session in realtime) without stripping the old
        attitude out of it.  *voice_note* says what the session's voice can
        do (the audio tags its TTS performs): it holds for the whole session,
        so it joins the base.
        """
        from roomkit_assistant.engine_audio import resolve_attitude

        self._base_system_prompt = settings.get("system_prompt", _DEFAULT_SYSTEM_PROMPT)
        if acp_projects(settings):
            self._base_system_prompt += (
                "\n\nWhen delegating coding work, ask the agent to put its findings and blockers "
                "first. While the worker runs or waits for approval, continue the current "
                "conversation and respond to new requests. When its result arrives, answer "
                "the user's original request "
                "in your own words and in their language. Start with the finding and what it "
                "means for them. If a completed report is truncated, use task_status for that "
                "task when you need the rest. Mention incomplete work explicitly. Give "
                "technical details when requested. In voice, give the finding directly in one or "
                "two spoken sentences. Omit report headings, Markdown and acknowledgements."
            )
        if voice_note:
            self._base_system_prompt = f"{self._base_system_prompt}\n\n{voice_note}"
        self._memory_recap = self._resume_context
        attitude = self._attitude or resolve_attitude(settings)
        if attitude:
            self._attitude = attitude
            if not self._attitude_name:
                self._attitude_name = settings.get("selected_attitude", "") or attitude
        return self._session_prompt()

    def _session_prompt(self) -> str:
        """The user's prompt, the memory recap, then the attitude section."""
        base = self._base_system_prompt
        if self._memory_recap:
            base = f"{base}\n\n{self._memory_recap}"
        return compose_attitude_prompt(base, self._attitude)

    async def _handle_tool_call(
        self,
        name: str,
        arguments: dict[str, Any],
    ) -> ToolOutput:
        """Handle built-in tools or forward to MCP manager.

        Unified 0.7.x ToolHandler signature: ``async (name, arguments) -> str``
        — shared by AIChannel and RealtimeVoiceChannel. Use
        ``roomkit.get_current_voice_session()`` if a session handle is ever
        needed here.
        """
        from roomkit.tools import current_tool_call

        app_info = self._mcp.get_app_tool_info(name) if self._mcp else None  # type: ignore[attr-defined]
        origin = current_tool_call()
        intent = (
            self._tool_intents.pop(origin.tool_call_id, "")  # type: ignore[attr-defined]
            if origin is not None and origin.tool_call_id
            else ""
        )
        call = ToolCall(
            id=uuid4().hex,
            name=name,
            arguments_json=json.dumps(arguments, ensure_ascii=False),
            resource_uri=app_info["uri"] if app_info else "",
            server_name=app_info["server"] if app_info else "",
            intent=intent,
        )
        try:
            self.tool_started.emit(call)  # type: ignore[attr-defined]
        except RuntimeError:
            pass  # Qt may already have destroyed the engine during teardown.

        try:
            output = await self._dispatch_tool_call(name, arguments)
        except asyncio.CancelledError:
            self._show_tool_result(
                ToolResult(call.id, "cancelled", '{"error": "Tool call stopped."}')
            )
            raise
        except Exception as failure:
            self._show_tool_result(
                ToolResult(call.id, "failed", json.dumps({"error": str(failure)}))
            )
            raise  # Providers must still receive ToolFailedError / ToolRefusedError.
        else:
            # Managers can return an unknown-tool envelope. Preserve it for
            # roomkit, but don't present an unserved call as a success. A
            # result with images (a drawing) shows its text in the chat's row.
            text = output if isinstance(output, str) else _output_text(output)
            try:
                body = json.loads(text)
            except (ValueError, RecursionError):
                body = None
            failed = isinstance(body, dict) and bool(body.get("error"))
            if name == desktop_context.TOOL_NAME and not failed:
                # The tool row is saved with the transcript. Keep the snapshot out of it.
                text = '{"status": "Desktop context checked"}'
            self._show_tool_result(ToolResult(call.id, "failed" if failed else "completed", text))
            return output

    def _show_tool_result(self, result: ToolResult) -> None:
        try:
            self.tool_finished.emit(result)  # type: ignore[attr-defined]
        except RuntimeError:
            pass

    async def _dispatch_tool_call(self, name: str, arguments: dict[str, Any]) -> ToolOutput:
        """Keep dispatch and provider failure semantics separate from UI events."""

        if name in self._disabled_tools:  # type: ignore[attr-defined]
            # Turned off in Integrations → Tools: never declared, never run.
            return '{"error": "Unknown tool"}'
        engine_result = await self._handle_engine_tool(name, arguments)
        if engine_result is not None:
            return engine_result

        builtin_result = handle_builtin_tool(name)
        if builtin_result is not None:
            return builtin_result

        # CLI tools before MCP. Both can take seconds, so both bracket the
        # watchdog — but CLI needs no cleanup_stale_fds, which exists for
        # anyio timers that only the MCP path leaks.
        if self._cli is not None and self._cli.has_tool(name):  # type: ignore[attr-defined]
            self._pending_tool_calls += 1  # type: ignore[attr-defined]
            self._watchdog.tool_call_started()  # type: ignore[attr-defined]
            try:
                return await self._cli.handle_tool_call(name, arguments)  # type: ignore[attr-defined]
            finally:
                self._pending_tool_calls -= 1  # type: ignore[attr-defined]
                self._watchdog.tool_call_ended()  # type: ignore[attr-defined]

        if self._mcp is None:  # type: ignore[attr-defined]
            # roomkit reads this envelope as "not served here", not a result.
            return '{"error": "Unknown tool"}'

        return await self._call_mcp_tool(self._mcp, name, arguments)

    async def _handle_engine_tool(self, name: str, arguments: dict[str, Any]) -> ToolOutput | None:
        """The built-ins that need the engine's state; None for any other tool."""
        from roomkit_assistant.desktop_tools import serves

        if name == desktop_context.TOOL_NAME:
            from roomkit import get_current_voice_session

            context = self._desktop_context
            if (
                context is None
                or not context.realtime
                or self._session is None
                or get_current_voice_session() is not self._session
            ):
                return '{"error": "Desktop context unavailable"}'
            return context.snapshot()
        if serves(name):
            return await self._call_desktop_tool(name, arguments)
        for tools in (self._files, self._web):  # type: ignore[attr-defined]
            if tools is not None and tools.serves(name):
                return await self._call_roomkit_tool(tools.call, name, arguments)
        if name == "end_conversation":
            return await self._hang_up()
        if name == "set_attitude":
            return await self._apply_attitude_by_name(arguments.get("name", ""))
        if name == "name_speaker":
            from roomkit_assistant.speaker_naming import name_speaker_tool

            return name_speaker_tool(self, arguments)
        if name == "generate_image":
            return await self._generate_image(arguments)
        if name == "recall_conversations":
            return await self._recall_conversations(arguments)
        if name == "coding_task_models":
            from roomkit.tools.context import current_tool_room_id

            room = current_tool_room_id()
            acp = self._acp  # type: ignore[attr-defined]
            return json.dumps(acp.models_in(room) if acp and room == self._room_id else [])
        return None

    async def _recall_conversations(self, arguments: dict[str, Any]) -> str:
        """Search every conversation in the history but this session's words
        (``memory.recall_conversations``), with the app's kit and its store.

        The history's titles are read off the loop, where a session's audio runs.
        """
        from roomkit import ToolFailedError

        from roomkit_assistant.conversations import ConversationStore
        from roomkit_assistant.memory import recall_conversations

        try:
            catalogue = await asyncio.to_thread(ConversationStore().list)
        except sqlite3.Error as exc:
            logger.exception("Could not read the conversation history")
            raise ToolFailedError("The conversation search failed.") from exc
        return await recall_conversations(
            getattr(self, "_kit", None),
            arguments,
            self._room_id,
            since=self._session_since,
            catalogue=catalogue,
        )

    async def _generate_image(self, arguments: dict[str, Any]) -> list[Any]:
        """Draw, show the image in the chat, and give the model what it drew:
        the text of it and a copy to look at (``drawing_result``).

        A drawing takes seconds, so it brackets the watchdog as a CLI tool does.
        """
        from roomkit import ToolRefusedError

        from roomkit_assistant.image_generation import drawing_result

        studio = self._images
        if studio is None:
            raise ToolRefusedError("Image generation is off in this session.")
        self._pending_tool_calls += 1
        self._watchdog.tool_call_started()
        try:
            drawing = await studio.draw(
                str(arguments.get("prompt") or ""),
                size=str(arguments.get("size") or "") or None,
                edit=bool(arguments.get("edit")),
                image_id=str(arguments.get("image_id") or "") or None,
            )
        finally:
            self._pending_tool_calls -= 1
            self._watchdog.tool_call_ended()
        self._add_image_cost(drawing.usage, studio.pricing())  # type: ignore[attr-defined]
        try:
            self.images_shown.emit(drawing.images)  # type: ignore[attr-defined]
        except RuntimeError:
            pass  # Qt may already have destroyed the engine during teardown.
        return drawing_result(drawing)

    async def _hang_up(self) -> str:
        """End the session once the goodbye is spoken (``session_ending``).

        roomkit waits for its end, a few seconds at most, and a second call
        changes nothing.
        """
        from roomkit import ToolRefusedError

        channel, session = self._channel, self._session  # type: ignore[attr-defined]
        if channel is None or session is None:
            raise ToolRefusedError("No voice session is open.")
        await channel.hang_up(session)
        return '{"status": "ok", "message": "The conversation is ending."}'

    async def _call_mcp_tool(
        self,
        mcp: MCPManager,
        name: str,
        arguments: dict[str, Any],
    ) -> str:
        """Run an MCP tool for the model; a failure raises ``ToolFailedError``."""
        self._pending_tool_calls += 1
        self._watchdog.tool_call_started()
        try:
            return await mcp.handle_tool_call(name, arguments)
        finally:
            self._pending_tool_calls -= 1
            self._watchdog.tool_call_ended()
            # MCP/anyio can leak orphaned timer callbacks under qasync when a
            # tool call fails or the server crashes.  Run a lightweight cleanup
            # after every MCP call to prevent 100% CPU spin loops.
            # timers_only=True: don't touch FD notifiers during an active session.
            cleanup_stale_fds(timers_only=True)

    async def _apply_attitude_by_name(self, name: str) -> str:
        """Look up an attitude by name and apply it.

        A missing or unknown name is refused (``ToolRefusedError``) with the
        names the model can pick from: Gemini reads any returned body as a
        success.
        """
        from roomkit import ToolRefusedError

        if not name:
            raise ToolRefusedError("Attitude name is required.")

        # Look up in presets
        from roomkit_assistant.constants import ATTITUDE_PRESETS

        for pname, ptext in ATTITUDE_PRESETS:
            if pname.lower() == name.lower():
                return await self._apply_attitude(pname, ptext)

        custom = self._custom_attitudes()
        for att in custom:
            if att.get("name", "").lower() == name.lower():
                return await self._apply_attitude(att["name"], att.get("text", ""))

        available = [n for n, _ in ATTITUDE_PRESETS]
        available += [att["name"] for att in custom if att.get("name")]
        raise ToolRefusedError(f"Unknown attitude '{name}'. Available: {', '.join(available)}.")

    def _custom_attitudes(self) -> list[dict]:
        """The user's custom attitudes, from the session's settings snapshot.

        Never ``load_settings()`` here: it reads every secret from the OS
        keyring, synchronously on the event loop (and may prompt the macOS
        Keychain) — mid-conversation, for one JSON list the session has.
        """
        try:
            attitudes = json.loads(self._session_settings.get("custom_attitudes", "[]"))
        except (json.JSONDecodeError, TypeError):
            return []
        if not isinstance(attitudes, list):
            return []
        return [att for att in attitudes if isinstance(att, dict)]

    async def _apply_attitude(self, name: str, description: str) -> str:
        """Apply a known attitude and update the live system prompt.

        Routing:

        * **Voice-channel mode** (``_ai_channel`` is set) — pushes the full
          prompt via the public ``AIChannel.set_system_prompt``.  ``AIChannel``
          builds context fresh every turn, so the new prompt takes effect on
          the next LLM turn.
        * **Realtime mode** (``_channel`` is a ``RealtimeVoiceChannel``) —
          calls the public ``reconfigure_session(session, system_prompt=…)``.
          That pushes a ``session.update`` to Gemini Live / OpenAI Realtime
          so the attitude changes mid-session without restarting.
        """
        self._attitude = description
        self._attitude_name = name

        new_prompt = self._session_prompt()

        if self._ai_channel is not None:
            # Voice-channel mode: AIChannel rebuilds context per turn, so this
            # takes effect on the next turn without dropping memory/tool state.
            self._ai_channel.set_system_prompt(new_prompt)
        elif self._channel is not None and hasattr(self._channel, "reconfigure_session"):
            # Realtime mode: push to the provider via the public API so the
            # agent switches tone mid-conversation without restarting.
            try:
                await self._channel.reconfigure_session(self._session, system_prompt=new_prompt)
            except Exception:
                logger.exception("reconfigure_session failed for attitude change")

        try:
            self.attitude_changed.emit(self._attitude_name)  # type: ignore[attr-defined]
        except Exception:
            pass
        return json.dumps(
            {
                "status": "ok",
                "attitude": name,
                "instruction": f"Adopt this attitude now: {description}",
            }
        )

    async def _call_desktop_tool(self, name: str, arguments: dict[str, Any]) -> ToolOutput:
        """Run a desktop tool (``desktop_tools``): its text, or its text and the
        image a screen capture or a photo took. A photo is also shown in the
        chat, where the user sees what the model looks at; a screen capture is
        not, the user has the screen before them.

        A capture or a paste can take seconds (GNOME asks the user first), so
        it brackets the watchdog as a CLI tool does. A refusal or failure
        raises ``ToolRefusedError`` / ``ToolFailedError``: Gemini reads any
        returned body as a success.
        """
        from roomkit_assistant.desktop_tools import call_desktop_tool

        output = await self._call_roomkit_tool(call_desktop_tool, name, arguments)
        if name == "camera_capture" and isinstance(output, list):
            self._show_photos(output)
        return output

    def _show_photos(self, parts: list[Any]) -> None:
        """Show in the chat the photos among a tool's *parts*; one the chat
        could not hold (not a PNG or JPEG data URL, too large) is left out."""
        from roomkit.providers.ai import AIImagePart

        from roomkit_assistant.images import ImageAttachment

        photos = []
        for part in parts:
            if not isinstance(part, AIImagePart):
                continue
            photo = ImageAttachment(name="Photo", data_url=part.url)
            try:
                photo.bytes()
            except ValueError:
                logger.warning("A photo the chat cannot show was left out of it")
                continue
            photos.append(photo)
        if not photos:
            return
        try:
            self.images_shown.emit(tuple(photos))  # type: ignore[attr-defined]
        except RuntimeError:
            pass  # Qt may already have destroyed the engine during teardown.

    async def _call_roomkit_tool(
        self, call: Any, name: str, arguments: dict[str, Any]
    ) -> ToolOutput:
        """Run a roomkit-tools tool (desktop, files, web) through *call*.

        A capture, a paste (GNOME asks the user first), a search or a long PDF
        can take seconds, so it brackets the watchdog as a CLI tool does. A
        refusal or failure raises ``ToolRefusedError`` / ``ToolFailedError``.
        """
        self._pending_tool_calls += 1
        self._watchdog.tool_call_started()
        try:
            output: ToolOutput = await call(name, arguments)
            return output
        finally:
            self._pending_tool_calls -= 1
            self._watchdog.tool_call_ended()

    async def handle_app_tool_call(
        self,
        origin_server: str,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> str:
        """Proxy a tool call initiated by an MCP App back through MCP.

        MCP App UIs are trusted only for their owning MCP server.  They cannot
        call built-in tools or tools registered by other MCP servers.
        """
        if self._mcp is None:
            return json.dumps({"error": "MCP not connected"})
        try:
            self._pending_tool_calls += 1
            self._watchdog.tool_call_started()
            try:
                return await self._mcp.handle_app_tool_call(origin_server, tool_name, arguments)
            finally:
                self._pending_tool_calls -= 1
                self._watchdog.tool_call_ended()
                cleanup_stale_fds(timers_only=True)
        except Exception as exc:
            logger.exception("MCP App tool call %r failed", tool_name)
            return json.dumps({"error": str(exc)})
