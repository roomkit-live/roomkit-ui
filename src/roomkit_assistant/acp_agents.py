"""Application-owned ACP workers and the conversation channels that delegate to them."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Collection, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from typing import Any

from roomkit import ACPChannel, DeliveryContext, DeliveryOutcome, StdioACPTransport, WaitForIdle
from roomkit.models import HookExecution, HookTrigger
from roomkit.tasks import (
    DelegateHandler,
    build_delegate_tool,
    setup_delegation,
    setup_realtime_delegation,
)
from roomkit.tools import PolicyExternalToolHandler, ToolDecision

from roomkit_assistant.acp_model import AgentModel, code_state_env, configure_session
from roomkit_assistant.acp_projects import ACPProject, accept_auth_status, action_summary
from roomkit_assistant.cleanup import app_sockets, registered_fds
from roomkit_assistant.cli_exec import search_path

logger = logging.getLogger(__name__)


@dataclass
class ACPPermission:
    project: ACPProject
    tool: str
    arguments: dict
    future: asyncio.Future[bool]
    task: ACPTask | None = None

    def answer(self, approved: bool) -> None:
        if not self.future.done():
            self.future.set_result(approved)


@dataclass(frozen=True)
class ACPTask:
    id: str
    room: str
    child_room: str
    project: ACPProject
    instruction: str
    status: str = "running"
    steps: int = 0
    last_action: str = ""
    output: str = ""
    model: AgentModel | None = None


class _Permissions(PolicyExternalToolHandler):
    def __init__(self, project: ACPProject, ask: Callable[[ACPPermission, str], None]) -> None:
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
        self.ask(permission, kwargs.get("room_id", ""))
        task_id = permission.task.id if permission.task else "unknown"
        loop = asyncio.get_running_loop()
        started = loop.time()
        logger.info("ACP task %s waiting for approval", task_id)
        try:
            return ToolDecision(approved=await permission.future)
        finally:
            logger.info(
                "ACP task %s left approval wait after %.2f s", task_id, loop.time() - started
            )


class _SummaryDelivery(WaitForIdle):
    """Observe the requesting assistant's turn, including time spent waiting for voice idle."""

    def __init__(
        self, workers: Collection[str], progress: Callable[[str, str, str], None]
    ) -> None:
        super().__init__()
        self.workers = workers
        self.progress = progress

    async def deliver(self, ctx: DeliveryContext) -> DeliveryOutcome:
        meta = ctx.metadata or {}
        task = meta.get("task_id")
        agent = meta.get("agent_id")
        if not (
            ctx.instruction
            and isinstance(task, str)
            and isinstance(agent, str)
            and agent in self.workers
        ):
            return await super().deliver(ctx)
        self.progress(ctx.room_id, task, "preparing")
        phase = "finished"
        try:
            outcome = await super().deliver(ctx)
            # Text and TTS return when the assistant's turn settles. Live
            # returns as soon as its provider accepts the instruction.
            if ctx.session_id and outcome.status == "sent":
                phase = "awaiting_voice"
            return outcome
        finally:
            self.progress(ctx.room_id, task, phase)


class _ProjectDelegation(DelegateHandler):
    def __init__(self, kit: Any, room: str, delivery: _SummaryDelivery) -> None:
        super().__init__(kit, delivery_strategy=delivery)
        self.room = room

    async def handle(self, room_id: str, calling_agent_id: str, arguments: dict) -> dict:
        if room_id != self.room:
            return {"error": "Project delegation is available in the original conversation."}
        if arguments.get("share_channels"):
            return {"error": "A project agent works in its own room."}
        return await super().handle(room_id, calling_agent_id, arguments)


class _ProjectConnection:
    """Keep session/new's model attached to the child room that opened it."""

    def __init__(
        self, connection: Any, project: ACPProject, report: Callable[[str, AgentModel], None]
    ) -> None:
        self.connection = connection
        self.project = project
        self.report = report
        self.can_close_session = False

    def __getattr__(self, name: str) -> Any:
        return getattr(self.connection, name)

    async def initialize(self, protocol_version: int, **kwargs: Any) -> Any:
        response = await self.connection.initialize(protocol_version, **kwargs)
        sessions = response.agent_capabilities.session_capabilities
        self.can_close_session = getattr(sessions, "close", None) is not None
        return response

    async def new_session(self, **kwargs: Any) -> Any:
        opened = await self.connection.new_session(**kwargs)
        room = kwargs.get("roomkit.live/roomId")
        try:
            settings = await configure_session(self.project, self.connection, opened)
        except (Exception, asyncio.CancelledError):
            # The channel only owns the session once new_session returns.
            if self.can_close_session:
                with suppress(Exception):
                    async with asyncio.timeout(2):
                        await self.connection.close_session(session_id=opened.session_id)
            raise
        if room and settings.model:
            self.report(room, settings.model)
        return opened


class _ProjectTransport(StdioACPTransport):
    """Keep the worker's pipes out of the session's qasync FD cleanup."""

    def __init__(
        self, project: ACPProject, command: list[str], report: Callable[[str, AgentModel], None]
    ) -> None:
        env = code_state_env() if project.agent == "roomkit-code" else {}
        super().__init__(command, cwd=project.folder, env={"PATH": search_path(), **env})
        self.project = project
        self.report = report
        self.fds: frozenset[int] = frozenset()

    async def open(self, client: Any, *, queue: Any) -> Any:
        async with app_sockets():
            before = registered_fds()
            connection = await super().open(client, queue=queue)
            accept_auth_status(connection)
            self.fds = registered_fds() - before
            return _ProjectConnection(connection, self.project, self.report)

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
        activity: Callable[[ACPTask], None],
        summary_progress: Callable[[str, str, str], None],
    ) -> None:
        self.kit = kit
        self.ask = ask
        self.activity = activity
        self.workers: dict[str, _ProjectTransport] = {}
        self.delivery = _SummaryDelivery(self.workers.keys(), summary_progress)
        self.running: dict[str, ACPTask] = {}
        self.finished_models: dict[str, list[dict]] = {}
        self.idle = asyncio.Event()
        self.idle.set()

        @kit.hook(HookTrigger.ON_TASK_DELEGATED, HookExecution.ASYNC, name="acp:started")
        async def started(event: Any, _context: Any) -> None:
            meta = event.metadata
            if worker := self.workers.get(meta["agent_id"]):
                task = ACPTask(
                    meta["task_id"],
                    event.room_id,
                    meta["child_room_id"],
                    worker.project,
                    meta["task_input"],
                )
                self.running[task.id] = task
                self.idle.clear()
                activity(task)

        @kit.hook(HookTrigger.ON_TOOL_CALL, HookExecution.ASYNC, name="acp:step")
        async def step(event: Any, context: Any) -> None:
            if event.channel_id not in self.workers:
                return
            task = self.running.get(context.room.metadata.get("task_id"))
            if task is not None and task.child_room == event.room_id:
                action = action_summary(event.name, event.arguments)
                if event.refused:
                    action += " (denied)"
                elif event.cancelled:
                    action += " (cancelled)"
                elif event.is_error:
                    action += " (failed)"
                task = replace(task, steps=task.steps + 1, last_action=action)
                self.running[task.id] = task
                activity(task)

        @kit.hook(HookTrigger.ON_TASK_COMPLETED, HookExecution.ASYNC, name="acp:completed")
        async def ended(event: Any, _context: Any) -> None:
            worker = self.workers.get(event.metadata["agent_id"])
            if worker is None:
                return
            task = self.running.pop(event.metadata["task_id"], None)
            if not self.running:
                self.idle.set()
            status = str(event.metadata["task_status"])
            if task is not None:
                activity(replace(task, status=status, output=event.content.body))
                self.finished_models.setdefault(task.room, []).append(self._model_info(task))
            completed(event.room_id, worker.project.label, status, event.content.body)

    def tasks_in(self, room: str) -> list[str]:
        return [task.id for task in self.running.values() if task.room == room]

    @staticmethod
    def _model_info(task: ACPTask) -> dict:
        return {
            "task_id": task.id,
            "task": task.instruction,
            "project": task.project.name,
            "agent": task.project.agent,
            "profile": task.model.profile if task.model else None,
            "model_at_start": task.model.name if task.model else None,
            "effort_at_start": (task.model.effort or None) if task.model else None,
        }

    def models_in(self, room: str) -> list[dict]:
        return [
            *self.finished_models.get(room, ()),
            *(self._model_info(t) for t in self.running.values() if t.room == room),
        ]

    def _model_opened(self, child_room: str, model: AgentModel) -> None:
        for task in self.running.values():
            if task.child_room == child_room:
                updated = replace(task, model=model)
                self.running[task.id] = updated
                self.activity(updated)
                return

    def _ask(self, permission: ACPPermission, child_room: str) -> None:
        permission.task = next(
            (task for task in self.running.values() if task.child_room == child_room), None
        )
        self.ask(permission)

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
                transport = _ProjectTransport(project, command, self._model_opened)
                channel = ACPChannel(
                    key,
                    transport=transport,
                    cwd=project.folder,
                    name=project.label,
                    external_tool_handler=_Permissions(project, self._ask),
                )
                self.kit.register_channel(channel)
                self.workers[key] = transport
            targets.append((key, project.label))
        keep = {key for key, _ in targets} | {
            task.project.channel_id for task in self.running.values()
        }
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
        handler = _ProjectDelegation(self.kit, room, self.delivery)
        if realtime:
            setup_realtime_delegation(channel, handler, tool=tool)
        else:
            setup_delegation(channel, handler, tool=tool)
        return tool.model_dump()
