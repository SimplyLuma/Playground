# SPDX-License-Identifier: Apache-2.0
"""MCP tool and result objects shared by the transport and tool groups."""
from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any, Callable


class ToolError(Exception):
    """A problem the agent can fix. The message is shown to the agent as the tool result."""


@dataclass
class Call:
    """One tools/call in flight."""
    request_id: Any
    progress_token: Any
    cancelled: Any


@dataclass
class Tool:
    name: str
    title: str
    description: str
    schema: dict
    handler: Callable[[Any, dict, Call], "ToolResult"]
    read_only: bool = False

    def describe(self) -> dict:
        return {"name": self.name, "title": self.title, "description": self.description, "inputSchema": self.schema,
                "annotations": {"title": self.title, "readOnlyHint": self.read_only, "destructiveHint": False,
                                "idempotentHint": self.read_only, "openWorldHint": False}}


@dataclass
class ToolResult:
    message: str
    data: Any = None
    images: list[tuple[str, str]] | None = None  # (base64, mime type)
    activity: str = ""                           # a summary for the history; "" means a plain tool line
    activity_kind: str = "tool"
    goal: str = ""
    logged: bool = False                         # the tool already wrote its own history line

    def to_content(self) -> dict:
        text = self.message
        if self.data is not None:
            text += "\n\n" + json.dumps(self.data, ensure_ascii=False, indent=1)
        content: list[dict] = [{"type": "text", "text": text}]
        for data, mime in self.images or []:
            content.append({"type": "image", "data": data, "mimeType": mime})
        result: dict[str, Any] = {"content": content, "isError": False}
        if self.data is not None:
            result["structuredContent"] = self.data if isinstance(self.data, dict) else {"items": self.data}
        return result
