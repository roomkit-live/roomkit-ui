"""Application-owned ACP workers and the conversation channels that delegate to them."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from roomkit import ACPChannel, StdioACPTransport
from roomkit.models import HookExecution, HookTrigger
from roomkit.tasks import (
    DelegateHandler,
    build_delegate_tool,
    setup_delegation,
    setup_realtime_delegation,
)
from roomkit.tools import PolicyExternalToolHandler, ToolDecision

from roomkit_assistant.acp_projects import ACPProject
from roomkit_assistant.cleanup import app_sockets, registered_fds
from roomkit_assistant.cli_exec import search_path


@dataclass
class ACPPermission:
    project: ACPProject
    tool: str
    arguments: dict
    future: asyncio.Future[bool]

    @property
    def question(self) -> str:
        return f"{self.project.label} requests {self.tool} in {self.project.folder}."

    def answer(self, approved: bool) -> None:
        if not self.future.done():
            self.future.set_result(approved)


class _Permissions(PolicyExternalToolHandler):
    def __init__(self, project: ACPProject, ask: Callable[[ACPPermission], None]) -> None:
        super().__init__()
        self.project = project
        self.ask = ask

    async def process_tool_call(
        self, tool_name: str, tool_input: dict, **kwargs: Any
    ) -> ToolDecision:
        decision = await super().process_tool_call(tool_name, tool_input, **kwargs)
        if not decision.approved or decision.modified_input is not None:
            return decision
        permission = ACPPermission(
            self.project, tool_name, tool_input, asyncio.get_running_loop().create_future()
        )
        self.ask(permission)
        return ToolDecision(approved=await permission.future)


class _ProjectDelegation(DelegateHandler):
    def __init__(self, kit: Any, room: str) -> None:
        super().__init__(kit)
        self.room = room

    async def handle(self, room_id: str, calling_agent_id: str, arguments: dict) -> dict:
        if room_id != self.room:
            return {"error": "Project delegation is available in the original conversation."}
        if arguments.get("share_channels"):
            return {"error": "A project agent works in its own room."}
        return await super().handle(room_id, calling_agent_id, arguments)


class _ProjectTransport(StdioACPTransport):
    """Keep the worker's pipes out of the session's qasync FD cleanup."""

    def __init__(self, project: ACPProject, command: list[str]) -> None:
        super().__init__(command, cwd=project.folder, env={"PATH": search_path()})
        self.project = project
        self.fds: frozenset[int] = frozenset()

    async def open(self, client: Any, *, queue: Any) -> Any:
        async with app_sockets():
            before = registered_fds()
            connection = await super().open(client, queue=queue)
            self.fds = registered_fds() - before
            return connection

    async def close(self) -> None:
        try:
            await super().close()
        finally:
            self.fds = frozenset()


class ACPAgents:
    def __init__(
        self,
        kit: Any,
        ask: Callable[[ACPPermission], None],
        completed: Callable[[str, str, str, str], None],
    ) -> None:
        self.kit = kit
        self.ask = ask
        self.workers: dict[str, _ProjectTransport] = {}
        self.running: dict[str, tuple[str, str]] = {}
        self.idle = asyncio.Event()
        self.idle.set()

        @kit.hook(HookTrigger.ON_TASK_DELEGATED, HookExecution.ASYNC, name="acp:started")
        async def started(event: Any, _context: Any) -> None:
            agent = event.metadata["agent_id"]
            if agent in self.workers:
                self.running[event.metadata["task_id"]] = (agent, event.room_id)
                self.idle.clear()

        @kit.hook(HookTrigger.ON_TASK_COMPLETED, HookExecution.ASYNC, name="acp:completed")
        async def ended(event: Any, _context: Any) -> None:
            worker = self.workers.get(event.metadata["agent_id"])
            if worker is None:
                return
            self.running.pop(event.metadata["task_id"], None)
            if not self.running:
                self.idle.set()
            status = str(event.metadata["task_status"])
            completed(event.room_id, worker.project.label, status, event.content.body)

    def tasks_in(self, room: str) -> list[str]:
        return [task for task, (_, parent) in self.running.items() if parent == room]

    @property
    def fds(self) -> frozenset[int]:
        return frozenset(fd for worker in self.workers.values() for fd in worker.fds)

    async def configure(
        self, projects: list[ACPProject], notice: Callable[[str], None]
    ) -> list[tuple[str, str]]:
        targets = []
        for project in projects:
            try:
                command = project.command()
            except ValueError as exc:
                notice(str(exc))
                continue
            key = project.channel_id
            if key not in self.workers:
                transport = _ProjectTransport(project, command)
                channel = ACPChannel(
                    key,
                    transport=transport,
                    cwd=project.folder,
                    name=project.label,
                    external_tool_handler=_Permissions(project, self.ask),
                )
                self.kit.register_channel(channel)
                self.workers[key] = transport
            targets.append((key, project.label))
        keep = {key for key, _ in targets} | {key for key, _ in self.running.values()}
        for key in self.workers.keys() - keep:
            channel = self.kit.get_channel(key)
            self.kit.unregister_channel(key)
            del self.workers[key]
            await channel.close()
        return targets

    def wire(
        self, channel: Any, room: str, targets: Sequence[tuple[str, str]], *, realtime: bool
    ) -> dict:
        tool = build_delegate_tool(list(targets))
        tool.parameters["properties"].pop("share_channels", None)
        handler = _ProjectDelegation(self.kit, room)
        if realtime:
            setup_realtime_delegation(channel, handler, tool=tool)
        else:
            setup_delegation(channel, handler, tool=tool)
        return tool.model_dump()
