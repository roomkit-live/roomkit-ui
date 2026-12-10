"""Files (roomkit-tools): what the assistant lists, reads, moves, copies and puts
in the Trash in the folders the user lets it reach — Downloads, Desktop and
Documents unless Settings → Integrations → Tools names others.

The tools are roomkit-tools' own (``list``, ``read``, ``pdf_read``, ``move``,
``copy``, ``make_directory``, ``trash``), on one roomkit-tools ``Workspace``
per session, which serializes the changes: its primary root is the home folder,
closed, and each chosen folder is a root of its own, so a path anywhere else
(``~/.ssh``, another folder of the home) is refused before anything is read.
Paths are absolute: each tool's description ends with the folders it may use.
A folder that no longer exists is left out; with none left, no file tool is
declared, since a dead tool teaches the model to call into a void.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

SETTING = "file_tool_folders"

# The tools that change the person's files: moved, copied, a folder made, put in
# the Trash (never deleted for good, never overwriting). They are session tools:
# a background task, away from the conversation where the person agreed, gets
# none of them.
FILE_CHANGE_TOOL_NAMES = ("move", "copy", "make_directory", "trash")

# Every file tool, in the order the model reads them.
FILE_TOOL_NAMES = ("list", "read", "pdf_read", *FILE_CHANGE_TOOL_NAMES)


def default_folders() -> list[Path]:
    """Downloads, Desktop and Documents, where this desktop keeps them (an XDG
    desktop may name them in its language, Windows may keep Documents in
    OneDrive)."""
    from PySide6.QtCore import QStandardPaths

    kinds = (
        QStandardPaths.StandardLocation.DownloadLocation,
        QStandardPaths.StandardLocation.DesktopLocation,
        QStandardPaths.StandardLocation.DocumentsLocation,
    )
    home = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.HomeLocation))
    found = [Path(QStandardPaths.writableLocation(kind)) for kind in kinds]
    # Qt answers the home folder itself for a location this desktop lacks.
    return [
        f for f in dict.fromkeys(found) if str(f) not in ("", ".") and f not in (home, Path.home())
    ]


def chosen_folders(settings: dict[str, Any]) -> list[Path]:
    """The folders the user chose; the defaults while the setting is empty."""
    raw = settings.get(SETTING, "")
    if not raw:
        return default_folders()
    try:
        folders = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return default_folders()
    if not isinstance(folders, list):
        return default_folders()
    return [Path(folder).expanduser() for folder in folders if isinstance(folder, str) and folder]


def stored(folders: list[Path]) -> str:
    """The setting's value for *folders*: a JSON array of their paths."""
    return json.dumps([str(folder) for folder in folders])


def _reachable(folders: list[Path]) -> list[Path]:
    """Each chosen folder that exists, resolved, without duplicates."""
    found: list[Path] = []
    for folder in folders:
        try:
            resolved = folder.resolve(strict=True)
        except OSError:
            logger.info("File tools: %s is not reachable, left out", folder)
            continue
        if resolved.is_dir() and resolved not in found:
            found.append(resolved)
    return found


class FileTools:
    """One session's file tools: their declarations and their calls."""

    def __init__(self, adapters: dict[str, Any], folders: list[Path]) -> None:
        self._adapters = adapters
        self.folders = folders

    @classmethod
    async def create(cls, settings: dict[str, Any], wanted: frozenset[str]) -> FileTools | None:
        """The file tools in *wanted*, on the folders the settings choose;
        None when none is wanted or no folder is reachable."""
        names = [name for name in FILE_TOOL_NAMES if name in wanted]
        folders = _reachable(chosen_folders(settings))
        if not names or not folders:
            return None
        from roomkit_tools import (
            CopyTool,
            ListTool,
            MakeDirectoryTool,
            MoveTool,
            PdfReadTool,
            ReadTool,
            TrashTool,
            Workspace,
        )
        from roomkit_tools.roomkit import Copy, List, MakeDirectory, Move, PdfRead, Read, Trash

        home = Path.home().resolve()
        if not home.is_dir():
            # No home folder to close: the first chosen folder is the root.
            home = folders[0]
        roots = [(str(folder), str(folder)) for folder in folders if folder != home]
        # The home folder chosen whole opens it; otherwise it stays closed
        # and only the chosen folders inside it (or elsewhere) are reachable.
        closed = [] if home in folders else [str(home)]
        workspace = Workspace(home).scoped(roots, closed)
        kinds = {
            "list": (List, ListTool),
            "read": (Read, ReadTool),
            "pdf_read": (PdfRead, PdfReadTool),
            "move": (Move, MoveTool),
            "copy": (Copy, CopyTool),
            "make_directory": (MakeDirectory, MakeDirectoryTool),
            "trash": (Trash, TrashTool),
        }
        adapters: dict[str, Any] = {}
        for name in names:
            adapter, tool_type = kinds[name]
            adapters[name] = adapter(await tool_type.create(workspace))
        return cls(adapters, folders)

    @property
    def definitions(self) -> list[dict[str, Any]]:
        """Each tool's declaration, its description ending with the folders."""
        where = ", ".join(str(folder) for folder in self.folders)
        note = f"\n\nFolders you may use, with absolute paths: {where}."
        return [
            {
                "type": "function",
                **adapter.definition,
                "description": adapter.definition.get("description", "") + note,
            }
            for adapter in self._adapters.values()
        ]

    def serves(self, name: str) -> bool:
        return name in self._adapters

    async def call(self, name: str, arguments: dict[str, Any]) -> str | list[Any]:
        """Run file tool *name*; roomkit-tools raises ``ToolRefusedError`` for a
        path outside the folders and ``ToolFailedError`` when reading fails."""
        output: str | list[Any] = await self._adapters[name].handler(name, arguments)
        return output
