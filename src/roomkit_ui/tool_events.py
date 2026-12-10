"""Per-invocation tool events shared by the engine and conversation UI."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments_json: str
    resource_uri: str = ""
    server_name: str = ""
    # What the call does, in the sentence the model wrote for the person
    # (roomkit's tool_call_intents); empty when it wrote none.
    intent: str = ""


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    status: Literal["completed", "failed", "cancelled"]
    text: str
