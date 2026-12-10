"""MCP (Model Context Protocol) client manager.

Connects to configured MCP servers, collects their tools, and routes
tool calls from the voice assistant to the correct server.

Each server's MCP context managers live inside their own long-running
asyncio Task so that anyio cancel-scopes are entered and exited in the
same task (required by anyio, which MCP uses internally) — and so the
servers can connect in parallel instead of one slow server stalling
session start for everyone.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shlex
import sys
import webbrowser
from collections.abc import Callable
from contextlib import AsyncExitStack
from typing import Any

from roomkit_assistant.cli_exec import resolve_command, search_path
from roomkit_assistant.env_config import parse_env_block
from roomkit_assistant.mcp_config import (
    invalid_header_lines,
    mcp_server_problem,
    parse_mcp_headers,
    uses_instructions,
    uses_skills,
    validate_mcp_http_url,
)
from roomkit_assistant.mcp_skills import (
    SKILLS_EXTENSION,
    SessionSkillServer,
    SkillServer,
    declares_skills,
    skill_label,
)

_CONNECT_TIMEOUT = 10  # seconds per connection step, per server
_STANDBY_CHECK_TIMEOUT = 2  # seconds for servers connected ahead to answer
_MAX_TOOL_PAGES = 1000  # a server paging on past this is not listing anything
_TOOL_CALL_TIMEOUT = 60  # seconds per tool call

# Says which JSON Schema draft a schema is written in: nothing a model reads.
_STRIP_SCHEMA_KEYS = {"$schema"}

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Scoped unraisable-hook install
# ---------------------------------------------------------------------------
#
# When an MCP task is cancelled, the streamable_http_client async generator
# may be finalized by GC in a different task context, triggering an anyio
# "Attempted to exit cancel scope in a different task" RuntimeError.  This
# is harmless but very noisy.  We install a hook to suppress it, but do so
# only while an MCPManager is active — touching ``sys.unraisablehook`` at
# module import time would silently affect every other library in the
# process (tests, pyinstaller bootstrap, etc.).

_hook_install_count = 0
_previous_unraisable_hook: Any = None


def _anyio_cancel_scope_hook(unraisable: sys.UnraisableHookArgs) -> None:
    exc = unraisable.exc_value
    if isinstance(exc, RuntimeError) and "cancel scope" in str(exc):
        logger.debug("Suppressed anyio cancel-scope error during cleanup: %s", exc)
        return
    prev = _previous_unraisable_hook or sys.__unraisablehook__
    prev(unraisable)


def _install_unraisable_hook() -> None:
    """Install the anyio-cancel-scope suppressor.  Idempotent, refcounted."""
    global _hook_install_count, _previous_unraisable_hook
    if _hook_install_count == 0:
        _previous_unraisable_hook = sys.unraisablehook
        sys.unraisablehook = _anyio_cancel_scope_hook
    _hook_install_count += 1


def _uninstall_unraisable_hook() -> None:
    """Restore whatever hook was in place before ``_install_unraisable_hook``."""
    global _hook_install_count, _previous_unraisable_hook
    if _hook_install_count == 0:
        return
    _hook_install_count -= 1
    if _hook_install_count == 0:
        # Only restore if nothing else has replaced us — don't stomp on a
        # later installer.
        if sys.unraisablehook is _anyio_cancel_scope_hook:
            sys.unraisablehook = _previous_unraisable_hook or sys.__unraisablehook__
        _previous_unraisable_hook = None


def _clean_schema(obj: Any) -> Any:
    """*obj*, a tool's JSON Schema, without the keys no model reads.

    ``additionalProperties`` stays: roomkit refuses an argument a closed schema
    does not know, names the real ones and shows the model the tool's schema
    for its next try.  Without it, a model guessing the arguments of a tool
    Tool Search hides reads only the server's own error, schema still unseen.
    roomkit takes the key out for Gemini, which rejects it.
    """
    if isinstance(obj, dict):
        return {k: _clean_schema(v) for k, v in obj.items() if k not in _STRIP_SCHEMA_KEYS}
    if isinstance(obj, list):
        return [_clean_schema(v) for v in obj]
    return obj


async def _list_all_tools(session: Any, name: str) -> list[Any]:
    """Every page of a server's ``tools/list``.

    The SDK answers one page; a server that pages its listing would lose
    every tool after the first.  A server that pages on without bringing
    anything new (an empty page that still carries a cursor, a cursor handed
    out twice), or past ``_MAX_TOOL_PAGES``, ends the reading with the tools
    read so far.
    """
    from mcp.types import PaginatedRequestParams

    tools: list[Any] = []
    seen: set[str] = set()
    cursor: str | None = None
    for _ in range(_MAX_TOOL_PAGES):
        params = PaginatedRequestParams(cursor=cursor) if cursor is not None else None
        page = await session.list_tools(params=params)
        tools.extend(page.tools)
        cursor = page.next_cursor
        if cursor is None:
            return tools
        if not page.tools or cursor in seen:
            logger.warning(
                "MCP server %r pages its tools without end; keeping %d", name, len(tools)
            )
            return tools
        seen.add(cursor)
    logger.warning(
        "MCP server %r: tool listing past %d pages; keeping %d", name, _MAX_TOOL_PAGES, len(tools)
    )
    return tools


async def negotiate_era(session: Any) -> None:
    """Open *session* on the newest protocol its server speaks.

    ``server/discover`` first (the 2026 protocol), the ``initialize``
    handshake when the server does not answer it: the policy of mcp's own
    ``Client(mode="auto")``, which this app's sessions do not go through.
    A server on the 2026 protocol declares its extensions there only — the
    MCP Skills extension among them (FastMCP 4, mcp 2.x servers).
    """
    from mcp.client._probe import negotiate_auto

    await negotiate_auto(session)


def _parse_stdio_config(cfg: dict[str, Any]) -> tuple[str, list[str], dict[str, str]]:
    """Parse a stdio server config into (command, args, env).

    shlex honours quoting, so executables with spaces in their path
    (e.g. ``"/Applications/My App/server"``) parse as one token.

    A macOS .app launched from the Dock inherits only
    ``/usr/bin:/bin:/usr/sbin:/sbin``, and the MCP SDK passes that PATH on:
    ``npx``/``uvx`` were not found, nor was ``node`` for a script starting
    ``#!/usr/bin/env node``. The command is resolved on ``search_path()``
    and the child gets that PATH too, unless the server declares its own.
    The SDK merges *env* over a handful of inherited variables (HOME, USER…),
    never the whole environment, so no PyInstaller library path leaks in.
    """
    command_parts = shlex.split(cfg.get("command", ""))
    # Not found: keep the name, so the SDK's spawn error names it.
    resolved = resolve_command(cfg.get("command", ""))
    command = resolved[0] if resolved else (command_parts[0] if command_parts else "")
    args = cfg.get("args", "")
    arg_list = command_parts[1:] + (shlex.split(args) if args else [])

    env = {"PATH": search_path(), **parse_env_block(cfg.get("env", ""))}
    return command, arg_list, env


def _request_headers(cfg: dict[str, Any]) -> dict[str, str] | None:
    """The headers an HTTP server's requests carry (``Authorization``…), None for none.

    A line left out is counted in the log, never shown: it may hold a credential.
    """
    raw = cfg.get("headers", "")
    if ignored := invalid_header_lines(raw):
        logger.warning(
            "MCP server %r: %d header line(s) are not 'Name: value' and are not sent",
            cfg.get("name", ""),
            ignored,
        )
    headers = parse_mcp_headers(raw)
    if cfg.get("auth") == "oauth2":
        # Only the OAuth provider supplies Authorization, including on retries.
        headers = {k: v for k, v in headers.items() if k.lower() != "authorization"}
    return headers or None


def _unique_names(configs: list[dict[str, Any]]) -> list[str]:
    """Each server's name, made its own: "Notes", then "Notes (2)".

    A tool is tied to its server by that name, and an MCP App may only call its
    own server's tools: two servers named alike would answer for each other.
    """
    names: list[str] = []
    for cfg in configs:
        base = name = cfg.get("name") or "<unnamed>"
        count = 1
        while name in names:
            count += 1
            name = f"{base} ({count})"
        names.append(name)
    return names


def _first_cause(exc: BaseException) -> BaseException:
    """The error inside the group(s) an anyio task group wraps it in."""
    while isinstance(exc, BaseExceptionGroup):
        exc = exc.exceptions[0]
    return exc


class MCPManager:
    """Manages connections to one or more MCP servers.

    With *standby*, they are connected before any session needs them
    (``session_standby``): ``leave_standby`` hands them to one.
    """

    def __init__(self, server_configs: list[dict[str, Any]], *, standby: bool = False) -> None:
        self._configs = server_configs
        self._standby = standby
        self._tools: list[dict[str, Any]] = []
        self._tool_to_session: dict[str, Any] = {}  # tool name → ClientSession
        self._tool_to_server: dict[str, str] = {}  # tool name → server name
        self._app_tools: dict[str, dict[str, str]] = {}  # tool name → {uri, server}
        # Servers that publish skills (and may serve them), in connection order.
        self._skill_sessions: list[tuple[str, Any]] = []
        # What each server published on using its tools: its id → (name, text).
        self._instructions: dict[str, tuple[str, str]] = {}
        self._close_event: asyncio.Event | None = None
        self._tasks: list[asyncio.Task] = []  # one long-lived task per server
        self._hook_installed = False
        self.failed_servers: list[str] = []  # names of servers that failed
        # Those that failed because the user must authorize the app first.
        self._sign_in_needed: set[str] = set()
        self._connected: dict[str, Any] = {}  # server name → ClientSession

    # -- lifecycle -----------------------------------------------------------

    async def connect_all(self) -> None:
        """Connect to every configured MCP server in parallel.

        One unreachable server no longer delays the others: total wait is
        the slowest single server (bounded by ``_CONNECT_TIMEOUT`` per
        step), not the sum across servers.
        """
        if not self._configs:
            return

        _install_unraisable_hook()
        self._hook_installed = True

        self._close_event = asyncio.Event()
        ready_events: list[asyncio.Event] = []
        for cfg, name in zip(self._configs, _unique_names(self._configs), strict=True):
            ready = asyncio.Event()
            ready_events.append(ready)
            self._tasks.append(asyncio.create_task(self._run_server(cfg, name, ready)))
        # Wait for every server to finish connecting (success or failure)
        await asyncio.gather(*(e.wait() for e in ready_events))

    async def leave_standby(self, *, check: bool) -> bool:
        """Hand servers connected ahead to the session that starts now.

        *check*: they have been waiting.  A server may have stopped, dropped the
        connection or changed its tools since, so each one's are read again;
        False when one fails, or had failed to connect: close them, and
        connect anew.
        """
        if check and not await self._refresh_tools():
            return False
        self._standby = False
        return True

    async def _refresh_tools(self) -> bool:
        if self.failed_servers or any(task.done() for task in self._tasks):
            return False
        servers = list(self._connected.items())
        try:
            async with asyncio.timeout(_STANDBY_CHECK_TIMEOUT):
                listings = await asyncio.gather(
                    *(_list_all_tools(session, name) for name, session in servers)
                )
        except Exception as exc:
            logger.info("MCP servers connected ahead no longer answer (%s)", type(exc).__name__)
            return False
        self._forget_tools()
        for (name, session), tools in zip(servers, listings, strict=True):
            self._register_tools(session, tools, name)
        return True

    def _forget_tools(self) -> None:
        self._tools.clear()
        self._tool_to_session.clear()
        self._tool_to_server.clear()
        self._app_tools.clear()

    async def _run_server(self, cfg: dict[str, Any], name: str, ready: asyncio.Event) -> None:
        """Long-lived task owning ONE server's MCP context managers.

        anyio requires cancel scopes to be entered and exited in the same
        task, so each server's AsyncExitStack lives entirely inside its own
        task — this is what allows the servers to connect in parallel.
        """
        problem = mcp_server_problem(cfg)
        if problem is not None:
            # A config error, said once: launching it would only fail (an empty
            # command is spawned as "" and denied).
            logger.error("MCP server %r not started: %s", name, problem)
            self.failed_servers.append(name)
            ready.set()
            return
        stack = AsyncExitStack()
        aborted = False
        try:
            await stack.__aenter__()
            logger.info("Connecting to MCP server %r ...", name)
            session = await asyncio.wait_for(
                self._connect_one(cfg, name, stack),
                timeout=_CONNECT_TIMEOUT,
            )
            tools = await asyncio.wait_for(
                _list_all_tools(session, name),
                timeout=_CONNECT_TIMEOUT,
            )
            self._register_tools(session, tools, name)
            if uses_skills(cfg) and declares_skills(session):
                self._skill_sessions.append((name, session))
            self._keep_instructions(cfg, session, name)
            self._connected[name] = session
            logger.info("MCP server %r: %d tools", name, len(tools))
            ready.set()

            # Keep context managers alive until close is requested
            if self._close_event is not None:
                await self._close_event.wait()
                logger.info("MCP server %r shutting down", name)

        except TimeoutError:
            logger.error("MCP server %r: timed out after %ds", name, _CONNECT_TIMEOUT)
            self.failed_servers.append(name)
        except asyncio.CancelledError:
            aborted = name not in self._connected
        except OSError as exc:
            # Its command is missing or not executable: the user's to fix, no traceback.
            logger.error("MCP server %r could not be started: %s", name, exc)
            self.failed_servers.append(name)
        except Exception:
            logger.exception("Failed to connect to MCP server %r", name)
            self.failed_servers.append(name)
        finally:
            if not aborted:
                ready.set()  # unblock connect_all on any exit path
            # Closed HERE, in the task that entered the stack: anyio cancel
            # scopes must exit in their own task.  Closing from another task
            # made anyio cancel this one instead, and the close then hung.
            error = await self._safe_close_stack(stack, name)
            if aborted:
                self._report_aborted(name, error)
                ready.set()
            logger.info("MCP server %r: stack closed", name)

    def _report_aborted(self, name: str, error: BaseException | None) -> None:
        """Say why *name* was cancelled while connecting.

        Either the session ended first, or its transport broke: anyio then
        cancels this task, and only closing the stack gives the error back.
        """
        self.failed_servers.append(name)
        cause = _first_cause(error) if error is not None else None
        if isinstance(cause, Exception):
            logger.error(
                "MCP server %r could not be reached: %s: %s", name, type(cause).__name__, cause
            )
        else:
            logger.warning(
                "MCP server %r: connection aborted (session ended before it connected)", name
            )

    def describe_failures(self) -> str:
        """The servers that failed, in a line for the chat; empty when none did."""
        return ", ".join(
            f"{name} (sign in first: Settings → Integrations → MCP servers → Authorize in browser)"
            if name in self._sign_in_needed
            else name
            for name in self.failed_servers
        )

    def _register_tools(self, session: Any, tools: list[Any], name: str) -> None:
        """Record a server's tools in the shared lookup tables."""
        for tool in tools:
            if tool.name in self._tool_to_session:
                logger.warning(
                    "MCP server %r tool %r ignored: name already registered by %r",
                    name,
                    tool.name,
                    self._tool_to_server.get(tool.name, "<unknown>"),
                )
                continue
            self._tool_to_session[tool.name] = session
            self._tool_to_server[tool.name] = name
            self._tools.append(
                {
                    "type": "function",
                    "name": tool.name,
                    "description": tool.description or "",
                    # mcp 2.0 renamed the SDK attribute inputSchema → input_schema
                    "parameters": _clean_schema(tool.input_schema or {}),
                }
            )
            # Track MCP App tools (tools with ui:// resourceUri)
            meta = getattr(tool, "meta", None)
            if isinstance(meta, dict):
                ui = meta.get("ui", {})
                if isinstance(ui, dict):
                    resource_uri = ui.get("resourceUri", "")
                    if isinstance(resource_uri, str) and resource_uri.startswith("ui://"):
                        self._app_tools[tool.name] = {
                            "uri": resource_uri,
                            "server": name,
                        }

    def _keep_instructions(self, cfg: dict[str, Any], session: Any, name: str) -> None:
        """Keep what *session*'s server published on using its tools.

        Read from the handshake ``negotiate_era`` settled: ``server/discover``
        on the 2026 protocol, ``initialize`` otherwise.  Kept by server (its
        id, else its name), so connecting it again replaces what it said
        before.  Nothing is kept when it published nothing, or when its user
        keeps it from the model.
        """
        key = str(cfg.get("id") or name)
        text = getattr(session, "instructions", None)
        if not isinstance(text, str) or not text.strip():
            self._instructions.pop(key, None)
            return
        if not uses_instructions(cfg):
            logger.info("MCP server %r: its instructions are not passed on (turned off)", name)
            self._instructions.pop(key, None)
            return
        self._instructions[key] = (name, text)
        logger.info("MCP server %r: %d characters of instructions", name, len(text))

    @staticmethod
    async def _safe_close_stack(stack: AsyncExitStack, name: str) -> BaseException | None:
        """Exit an exit stack; what it raises is returned, never raised."""
        try:
            await stack.__aexit__(None, None, None)
        except BaseException as exc:
            logger.debug(
                "Suppressed error closing MCP stack for %r",
                name,
            )
            return exc
        return None

    def _consent_opener(self, name: str) -> Callable[[str], None]:
        """How *name*'s consent page is shown during a session.

        Never in standby, where nobody asked for anything, nor while it
        connects: a connection step is given ten seconds, too
        few to sign in, and the browser would open on a page whose answer
        nobody waits for any more.  The chat sends the user to Settings, where
        the wait is long enough.  Once connected (a token that could not be
        renewed, a scope a tool needs), the call waits for the browser.
        """

        def open_consent(url: str) -> None:
            if self._standby or name not in self._connected:
                self._sign_in_needed.add(name)
                raise RuntimeError("the server asks the user to sign in; authorize it in Settings")
            webbrowser.open(url)

        return open_consent

    async def _get_auth_provider(
        self,
        cfg: dict[str, Any],
        name: str,
        stack: AsyncExitStack,
    ) -> Any | None:
        """Return an ``OAuthClientProvider`` (httpx2.Auth) if OAuth is configured."""
        if cfg.get("auth") != "oauth2":
            return None

        from roomkit_assistant.mcp_auth import create_oauth_provider

        provider, callback_server = await create_oauth_provider(
            server_url=cfg.get("url", ""),
            server_name=cfg.get("id") or cfg.get("name", ""),
            client_id=cfg.get("oauth_client_id") or None,
            client_secret=cfg.get("oauth_client_secret") or None,
            scopes=cfg.get("oauth_scopes") or None,
            open_url=self._consent_opener(name),
        )
        stack.push_async_callback(callback_server.stop)
        return provider

    async def _connect_one(
        self,
        cfg: dict[str, Any],
        name: str,
        stack: AsyncExitStack,
    ) -> Any:
        """Open transport + ClientSession for a single server config."""
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        transport = cfg.get("transport", "stdio")

        if transport == "stdio":
            command, arg_list, env = _parse_stdio_config(cfg)

            params = StdioServerParameters(
                command=command,
                args=arg_list,
                env=env,
            )
            streams = await stack.enter_async_context(
                stdio_client(params),
            )
            read_stream, write_stream = streams

        elif transport == "sse":
            from mcp.client.sse import sse_client

            url = validate_mcp_http_url(cfg.get("url", ""))
            auth = await self._get_auth_provider(cfg, name, stack)
            streams = await stack.enter_async_context(
                sse_client(url, headers=_request_headers(cfg), auth=auth)
            )
            read_stream, write_stream = streams

        elif transport == "streamable_http":
            from mcp.client.streamable_http import streamable_http_client

            url = validate_mcp_http_url(cfg.get("url", ""))
            auth = await self._get_auth_provider(cfg, name, stack)
            headers = _request_headers(cfg)
            http_client = None
            if auth is not None or headers:
                from mcp.shared._httpx_utils import create_mcp_http_client

                http_client = create_mcp_http_client(headers=headers, auth=auth)
                stack.push_async_callback(http_client.aclose)
            streams = await stack.enter_async_context(
                streamable_http_client(url, http_client=http_client),
            )
            read_stream, write_stream = streams[0], streams[1]

        else:
            raise ValueError(f"Unknown MCP transport: {transport!r}")

        # A server may publish skills only to a client that says it reads them.
        extensions: dict[str, dict[str, Any]] | None = (
            {SKILLS_EXTENSION: {}} if uses_skills(cfg) else None
        )
        session = await stack.enter_async_context(
            ClientSession(read_stream, write_stream, extensions=extensions),
        )
        await negotiate_era(session)
        return session

    async def close_all(self) -> None:
        """Signal the server tasks to exit and wait for cleanup."""
        logger.info("close_all: signalling shutdown")
        if self._close_event:
            self._close_event.set()
        else:
            # _close_event is None → connect_all raised before setting it.
            # Cancel the tasks directly to avoid a 15s hang.
            for task in self._tasks:
                task.cancel()
        if self._tasks:
            logger.info(
                "close_all: waiting for %d server task(s) (timeout=15s) …", len(self._tasks)
            )
            try:
                # Use asyncio.wait (not wait_for) to avoid auto-cancelling
                # the tasks on timeout — they need uninterrupted time to
                # properly terminate MCP subprocesses.
                done, pending = await asyncio.wait(self._tasks, timeout=15)
                if not pending:
                    logger.info("close_all: all server tasks finished normally")
                else:
                    logger.warning("close_all: %d task(s) timed out, cancelling", len(pending))
                    for task in pending:
                        task.cancel()
                    for task in pending:
                        try:
                            await task
                        except asyncio.CancelledError:
                            pass
            except Exception:
                logger.exception("Error during MCP shutdown")
        self._tasks = []
        self._forget_tools()
        self._skill_sessions.clear()
        self._instructions.clear()
        self._connected.clear()
        if self._hook_installed:
            _uninstall_unraisable_hook()
            self._hook_installed = False
        logger.info("close_all: done")

    # -- tools ---------------------------------------------------------------

    def get_tools(self) -> list[dict[str, Any]]:
        """Return discovered tools in roomkit format."""
        return list(self._tools)

    def skill_servers(self) -> list[SkillServer]:
        """The connected servers that publish skills, each under its own label."""
        taken: set[str] = set()
        servers = []
        for name, session in self._skill_sessions:
            label = skill_label(name, taken)
            taken.add(label)
            servers.append(SkillServer(label=label, name=name, server=SessionSkillServer(session)))
        return servers

    def instructions(self) -> dict[str, str]:
        """What the connected servers published on using their tools, each
        under the label the model reads it by (``skill_label``): roomkit's
        ``server_instructions=``, which sets each apart, bounds it and logs a
        cut.  A server that published none, or whose instructions its user
        turned off, is not there."""
        taken: set[str] = set()
        labelled: dict[str, str] = {}
        for name, text in self._instructions.values():
            label = skill_label(name, taken)
            taken.add(label)
            labelled[label] = text
        return labelled

    def get_app_tool_info(self, tool_name: str) -> dict[str, str] | None:
        """Return ``{uri, server}`` if *tool_name* is an MCP App tool."""
        return self._app_tools.get(tool_name)

    def get_tool_server(self, tool_name: str) -> str | None:
        """Return the configured server that owns *tool_name*, if discovered."""
        return self._tool_to_server.get(tool_name)

    async def read_resource(self, tool_name: str, uri: str) -> str | None:
        """Fetch an MCP resource (e.g. ``ui://`` HTML) from the owning server."""
        session = self._tool_to_session.get(tool_name)
        if session is None:
            logger.warning("read_resource: no session for tool %r", tool_name)
            return None
        try:
            # mcp 2.x takes the URI as a str; an AnyUrl fails its validation.
            result = await asyncio.wait_for(
                session.read_resource(uri),
                timeout=_CONNECT_TIMEOUT,
            )
            for content in result.contents:
                if hasattr(content, "text"):
                    return str(content.text)
        except Exception:
            logger.exception("read_resource(%r, %r) failed", tool_name, uri)
        return None

    async def handle_tool_call(
        self,
        name: str,
        arguments: dict[str, Any],
    ) -> str:
        """Route a tool call to the owning MCP server and return the result.

        Matches the 0.7.x unified ``ToolHandler`` signature: ``async
        (name, arguments) -> str``. A call that ran and failed raises
        ``ToolFailedError``: Gemini reads any returned body as a success, and
        only a raised failure reaches it under its ``error`` key.
        """
        from mcp.shared.exceptions import MCPError
        from roomkit import ToolFailedError

        mcp_session = self._tool_to_session.get(name)
        if mcp_session is None:
            # roomkit reads this envelope as "not served here", not a result.
            return json.dumps({"error": f"Unknown tool: {name}"})

        try:
            result = await asyncio.wait_for(
                mcp_session.call_tool(name, arguments),
                timeout=_TOOL_CALL_TIMEOUT,
            )
        except TimeoutError:
            logger.error("MCP tool call %r timed out after %ds", name, _TOOL_CALL_TIMEOUT)
            raise ToolFailedError(f"Tool call timed out after {_TOOL_CALL_TIMEOUT}s") from None
        except MCPError as exc:
            # The server's own words, as an is_error result would carry them.
            logger.warning("MCP tool call %r failed: %s", name, exc)
            raise ToolFailedError(exc.message) from exc
        except Exception as exc:
            # The message can hold anything (a URL, a path): the log keeps it,
            # the model reads the class only — roomkit's rule for a failure.
            logger.exception("MCP tool call %r failed", name)
            raise ToolFailedError(f"The MCP server call failed ({type(exc).__name__})") from exc
        output = "\n".join(c.text for c in result.content if hasattr(c, "text"))
        if result.is_error:  # mcp 2.0 renamed isError → is_error
            raise ToolFailedError(output or f"Tool {name!r} reported an error")
        return json.dumps({"result": output})

    async def handle_app_tool_call(
        self,
        origin_server: str,
        name: str,
        arguments: dict[str, Any],
    ) -> str:
        """Route an MCP App ``tools/call`` only to tools from the same server."""
        owner = self.get_tool_server(name)
        if owner is None:
            logger.warning(
                "Blocked MCP App tool call from %r to unknown tool %r",
                origin_server,
                name,
            )
            return json.dumps({"error": "Tool is not available to this MCP App"})
        if owner != origin_server:
            logger.warning(
                "Blocked MCP App tool call from %r to tool %r owned by %r",
                origin_server,
                name,
                owner,
            )
            return json.dumps({"error": "Tool is not available to this MCP App"})
        from roomkit import ToolFailedError

        try:
            return await self.handle_tool_call(name, arguments)
        except ToolFailedError as failure:
            # The app reads the envelope (mcp_app_bridge), not an exception.
            return json.dumps({"error": failure.message})
