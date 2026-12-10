"""A delegated result kept with its originating conversation."""

from __future__ import annotations

from dataclasses import dataclass

from roomkit_assistant.acp_adapters import AGENTS

_AGENT_PREFIXES = tuple(f"{name} · " for name, _ in AGENTS.values())


@dataclass(frozen=True)
class AgentResult:
    project: str
    status: str
    output: str

    @property
    def project_name(self) -> str:
        if self.project.startswith(_AGENT_PREFIXES):
            return self.project.partition(" · ")[2]
        return self.project

    def message(self) -> dict:
        header = f"{self.project} — {self.status}"
        return {
            "kind": "message",
            "role": "assistant",
            "text": header,
            "agent_output": self.output,
            "agent_project": self.project,
            "task_status": self.status,
        }

    @classmethod
    def from_message(cls, entry: dict) -> AgentResult | None:
        if entry.get("role") != "assistant" or entry.get("images"):
            return None
        text = entry.get("text", "")
        project, status = entry.get("agent_project"), entry.get("task_status")
        if project is None and status is None:
            # Earlier snapshots kept only the exact generated heading and body.
            header = text.partition("\n\n")[0]
            project, _, status = header.rpartition(" — ")
            if (
                "\n" in header
                or not project.startswith(_AGENT_PREFIXES)
                or status not in ("completed", "failed", "cancelled")
            ):
                return None
        if not isinstance(project, str) or not isinstance(status, str):
            return None
        header = f"{project} — {status}"
        if text == header:
            output = entry.get("agent_output", "")
            return cls(project, status, output if isinstance(output, str) else "")
        if text.startswith(header + "\n\n"):
            return cls(project, status, text[len(header) + 2 :])
        return None
