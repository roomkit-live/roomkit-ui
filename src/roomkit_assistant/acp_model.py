"""Identify the model of one ACP session without sending a prompt."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from roomkit_assistant.acp_projects import ACPProject

MODEL_TOOL = {
    "name": "coding_task_models",
    "description": (
        "Look up the coding agent profile and model used for delegated tasks in this "
        "conversation. Use when asked which model the coding agent is using."
    ),
    "parameters": {"type": "object", "properties": {}},
}


@dataclass(frozen=True)
class AgentModel:
    name: str
    profile: str = ""

    @property
    def label(self) -> str:
        return f"{self.profile} · {self.name}" if self.profile else self.name


def code_state_env() -> dict[str, str]:
    """Forward the same Code storage location when probing and running the worker."""
    return {
        key: os.environ[key]
        for key in ("ROOMKIT_CODE_STATE_DIR", "XDG_DATA_HOME")
        if os.environ.get(key)
    }


def _code_session(folder: str, session_id: str) -> AgentModel | None:
    # Code 0.8 returns its room ID from session/new. Its saved conversation
    # settings record the effective model per agent, including session overrides.
    root = os.environ.get("ROOMKIT_CODE_STATE_DIR")
    if root:
        state = Path(root)
        if not state.is_absolute():
            state = Path(folder) / state
    elif sys.platform == "darwin":
        state = Path.home() / "Library/Application Support/roomkit-code"
    else:
        data = Path(os.environ.get("XDG_DATA_HOME", ""))
        state = (data if data.is_absolute() else Path.home() / ".local/share") / "roomkit-code"
    try:
        workspace = os.fsencode(Path(folder).resolve())
        local = state / "projects" / hashlib.sha256(workspace).hexdigest()
        uri = (local / "history.sqlite3").as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=0.15)) as db:
            row = db.execute(
                "SELECT json_extract(r.data, '$.metadata._conversation_state.active_agent_id'),"
                " s.value FROM rooms r JOIN private_state s ON s.room_id=r.id "
                "WHERE r.id=? AND s.key='roomkit_code:settings'",
                (session_id,),
            ).fetchone()
        if not row or not isinstance(row[0], str):
            return None
        agent, settings = row
        model = json.loads(settings)["agents"][agent]["model"]
        if not isinstance(model, str) or not model:
            return None
    except (OSError, RuntimeError, sqlite3.Error, ValueError, KeyError, TypeError):
        return None
    for directory in (local, state):
        try:
            label = json.loads((directory / "agents.json").read_bytes())["agents"][agent]["label"]
        except (OSError, KeyError, TypeError, ValueError):
            continue
        if isinstance(label, str) and label:
            return AgentModel(model, label)
    return AgentModel(model, agent)


async def session_model(project: ACPProject, opened: Any) -> AgentModel | None:
    for option in getattr(opened, "config_options", None) or ():
        if option.id == "model" or getattr(option, "category", None) == "model":
            value = option.current_value
            if isinstance(value, str) and value:
                return AgentModel(value)
    if project.agent == "roomkit-code":
        return await asyncio.to_thread(_code_session, project.folder, opened.session_id)
    return None
