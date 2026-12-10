"""The next session's MCP servers, connected while the wake word waits.

A wake phrase is followed by a request: connecting the servers then, a second
for one that starts a program, was a silence the user heard.
"""

import asyncio
import json
import sys

import pytest

from roomkit_assistant.engine import Engine
from roomkit_assistant.engine_state import EngineState
from roomkit_assistant.session_standby import SessionStandby

# A real server, one line logged per start, whose tools are the words of a file.
_SERVER = """
import json, os, pathlib, sys

folder = pathlib.Path(sys.argv[1])
with open(folder / "starts", "a") as log:
    log.write(f"{os.getpid()}\\n")
for line in sys.stdin:
    message = json.loads(line)
    method, request_id = message.get("method"), message.get("id")
    if request_id is None:
        continue
    if method == "initialize":
        result = {
            "protocolVersion": message["params"]["protocolVersion"],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "t", "version": "1"},
        }
    elif method == "tools/list":
        names = (folder / "tools").read_text().split()
        if "exit" in names:
            sys.exit(1)
        result = {"tools": [{"name": n, "inputSchema": {"type": "object"}} for n in names]}
    else:
        error = {"code": -32601, "message": "Method not found"}
        print(json.dumps({"jsonrpc": "2.0", "id": request_id, "error": error}), flush=True)
        continue
    print(json.dumps({"jsonrpc": "2.0", "id": request_id, "result": result}), flush=True)
"""


class Server:
    def __init__(self, folder) -> None:
        self.folder = folder
        (folder / "server.py").write_text(_SERVER)
        self.tools("roll")
        self.config = {
            "name": "Dice",
            "transport": "stdio",
            "command": sys.executable,
            "args": f"{folder / 'server.py'} {folder}",
        }
        self.settings = {"mcp_servers": json.dumps([self.config])}

    def tools(self, names: str) -> None:
        (self.folder / "tools").write_text(names)

    @property
    def starts(self) -> int:
        log = self.folder / "starts"
        return len(log.read_text().split()) if log.exists() else 0


@pytest.fixture
def server(tmp_path) -> Server:
    return Server(tmp_path)


@pytest.fixture
async def standby():
    standby = SessionStandby()
    yield standby
    await asyncio.wait_for(standby.close(), 20)


@pytest.fixture
async def engine(qapp):
    engine = Engine()
    yield engine
    if engine._mcp is not None:
        await engine._mcp.close_all()
    await asyncio.wait_for(engine.shutdown(), 20)


async def connected(standby: SessionStandby) -> None:
    assert standby._ahead is not None
    await asyncio.wait_for(asyncio.shield(standby._ahead.connecting), 10)


def names(tools: list[dict]) -> list[str]:
    return [tool["name"] for tool in tools]


async def test_a_session_finds_its_servers_connected(engine, server):
    engine.keep_ready(server.settings)
    await connected(engine._standby)
    assert server.starts == 1

    tools = await engine._setup_mcp_tools(server.settings)

    assert names(tools) == ["roll"]
    assert server.starts == 1  # taken over, not started again
    assert engine._standby._ahead is None


async def test_tools_a_server_changed_meanwhile_are_read_again(engine, server):
    engine.keep_ready(server.settings)
    await connected(engine._standby)
    server.tools("roll heal")

    assert names(await engine._setup_mcp_tools(server.settings)) == ["roll", "heal"]


async def test_a_server_that_stopped_meanwhile_is_started_again(engine, server):
    engine.keep_ready(server.settings)
    await connected(engine._standby)
    server.tools("exit")  # what it does when the session reads its tools
    taken = asyncio.create_task(engine._standby.take([server.config]))
    assert await asyncio.wait_for(taken, 10) is None

    server.tools("roll")
    assert names(await engine._setup_mcp_tools(server.settings)) == ["roll"]
    assert server.starts == 2


async def test_other_servers_than_the_sessions_are_closed(standby, server):
    standby.prepare(server.settings)
    await connected(standby)

    assert await standby.take([{**server.config, "name": "Other"}]) is None


async def test_a_session_started_meanwhile_waits_for_the_same_connection(standby, server):
    standby.prepare(server.settings)

    mcp = await asyncio.wait_for(standby.take([server.config]), 10)

    assert mcp is not None and names(mcp.get_tools()) == ["roll"]
    assert server.starts == 1
    await mcp.close_all()


async def test_saving_settings_reconnects_only_what_changed_or_failed(standby, server):
    standby.prepare(server.settings)
    await connected(standby)
    standby.prepare(server.settings)
    assert server.starts == 1

    standby._ahead.mcp.failed_servers.append("Dice")  # authorized since, say
    standby.prepare(server.settings)
    await connected(standby)
    assert server.starts == 2

    standby.prepare({"mcp_servers": "[]"})
    assert standby._ahead is None


async def test_a_start_cancelled_while_it_takes_them_leaves_none_running(standby, server):
    standby.prepare(server.settings)
    mcp = standby._ahead.mcp
    taking = asyncio.create_task(standby.take([server.config]))
    await asyncio.sleep(0)
    taking.cancel()
    with pytest.raises(asyncio.CancelledError):
        await taking

    await asyncio.wait_for(standby.close(), 20)
    assert mcp._tasks == []


async def test_servers_connect_between_sessions_never_during_one(engine, server, monkeypatch):
    prepared = []
    monkeypatch.setattr(engine._standby, "prepare", prepared.append)
    engine._state = EngineState.ACTIVE
    engine.keep_ready(server.settings)
    assert prepared == []

    await engine.stop()
    await asyncio.sleep(0.2)
    assert prepared == [server.settings]

    engine.keep_ready(None)
    engine._state = EngineState.ACTIVE
    await engine.stop()
    await asyncio.sleep(0.2)
    assert len(prepared) == 1
