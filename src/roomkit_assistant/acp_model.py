"""Read and configure the project settings of an ACP session."""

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

CODE_MODES = {
    "ask": "Ask · Confirm actions",
    "plan": "Plan · Explore and propose changes",
    "yolo": "YOLO · Run tools without routine approvals",
}

MODEL_TOOL = {
    "name": "coding_task_models",
    "description": (
        "Look up the profile, model and reasoning effort of delegated coding tasks "
        "in this conversation."
    ),
    "parameters": {"type": "object", "properties": {}},
}


@dataclass(frozen=True)
class AgentModel:
    name: str
    profile: str = ""
    effort: str = ""

    @property
    def label(self) -> str:
        parts = (self.profile, self.name, f"Effort {self.effort}" if self.effort else "")
        return " · ".join(filter(None, parts))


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


@dataclass(frozen=True)
class SessionChoice:
    id: str | None
    current: str
    values: dict[str, str]


@dataclass(frozen=True)
class SessionSettings:
    model: AgentModel | None
    choices: dict[str, SessionChoice]
    unavailable: tuple[str, ...] = ()
    agent_version: str = ""


def _choices(opened: Any) -> dict[str, SessionChoice]:
    choices: dict[str, SessionChoice] = {}
    for option in getattr(opened, "config_options", None) or ():
        if option.type != "select":
            continue
        if option.id == "collaboration_mode":
            key = "collaboration_mode"
        elif option.category == "mode" or option.id == "mode":
            key = "mode"
        elif option.category == "model" or option.id == "model":
            key = "model"
        elif option.category == "thought_level" or option.id in (
            "effort",
            "thought_level",
            "reasoning_effort",
            "reasoning-effort",
        ):
            key = "effort"
        else:
            continue
        # ACP select menus can contain groups instead of individual values.
        values = {
            entry.value: entry.name
            for item in option.options
            for entry in getattr(item, "options", (item,))
        }
        choices.setdefault(key, SessionChoice(option.id, option.current_value, values))
    if "mode" not in choices and (modes := getattr(opened, "modes", None)):
        choices["mode"] = SessionChoice(
            None, modes.current_mode_id, {mode.id: mode.name for mode in modes.available_modes}
        )
    return choices


async def configure_session(
    project: ACPProject, connection: Any, opened: Any, *, preview: bool = False
) -> SessionSettings:
    choices = _choices(opened)
    # Setting a model can replace the effort menu. Read it back before setting effort.
    preferences = ("mode", "model", "collaboration_mode", "effort")
    for key in preferences:
        value = getattr(project, key)
        if not value or (key == "mode" and project.agent == "roomkit-code"):
            continue
        option = choices.get(key)
        if option and value in option.values and value != option.current:
            if option.id is None:
                await connection.set_session_mode(session_id=opened.session_id, mode_id=value)
                opened.modes.current_mode_id = value
                choices = _choices(opened)
                continue
            updated = await connection.set_config_option(
                session_id=opened.session_id, config_id=option.id, value=value
            )
            opened.config_options = updated.config_options
            choices = _choices(opened)

    if project.agent == "roomkit-code":
        # Code accepts --mode at launch for every session in this worker.
        choices["mode"] = SessionChoice(None, project.mode, CODE_MODES)
    unavailable = tuple(
        key
        for key in preferences
        if (value := getattr(project, key))
        and (
            key not in choices or choices[key].current != value or value not in choices[key].values
        )
    )
    if unavailable and not preview:
        key = unavailable[0]
        label = key.replace("_", " ")
        raise ValueError(
            f"{project.label} cannot use the selected {label} “{getattr(project, key)}”. "
            "Review the project in Settings → Integrations → ACP agents."
        )
    model = None
    if selected := choices.get("model"):
        effort = choices.get("effort")
        model = AgentModel(selected.current, effort=effort.current if effort else "")
    elif project.agent == "roomkit-code":
        model = await asyncio.to_thread(_code_session, project.folder, opened.session_id)
    return SessionSettings(model, choices, unavailable)
