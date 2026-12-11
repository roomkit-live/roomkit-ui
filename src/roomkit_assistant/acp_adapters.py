"""Locate coding agents and plan user-local installs of their ACP adapters."""

from __future__ import annotations

import shlex
import shutil
import sys
from pathlib import Path

from roomkit_assistant.cli_exec import resolve_command
from roomkit_assistant.components import Installer, InstallPlan
from roomkit_assistant.paths import data_dir

AGENTS = {
    "roomkit-code": ("roomkit-code", "roomkit-code --acp"),
    "claude-code": ("Claude Code", "claude-agent-acp"),
    "codex": ("Codex", "codex-acp"),
}

ADAPTER_PACKAGES = {
    "claude-code": "@agentclientprotocol/claude-agent-acp@0.117.0",
    "codex": "@agentclientprotocol/codex-acp@2.13.0",
}


def _prefix() -> Path:
    return data_dir() / "acp-adapters"


def agent_command(agent: str) -> list[str] | None:
    command = AGENTS[agent][1]
    existing = resolve_command(command)
    if existing or agent not in ADAPTER_PACKAGES:
        return existing
    bindir = _prefix() if sys.platform == "win32" else _prefix() / "bin"
    binary = shutil.which(command, path=str(bindir))
    return [binary] if binary else None


def adapter_install_plan(agent: str) -> InstallPlan:
    package = ADAPTER_PACKAGES[agent]
    npm = resolve_command("npm")
    node = resolve_command("node")
    if npm and node and sys.platform == "win32":
        # QProcess starts executables directly. Use npm's JS entry point on Windows.
        cli = Path(npm[0]).parent / "node_modules" / "npm" / "bin" / "npm-cli.js"
        npm = [*node, str(cli)] if cli.is_file() else None
    if not npm or not node:
        return InstallPlan(
            Installer.NONE, note="Install Node.js with npm, then reopen this dialog."
        )
    argv = (*npm, "install", "--global", "--prefix", str(_prefix()), package)
    return InstallPlan(Installer.APP, argv=argv, command=shlex.join(argv))
