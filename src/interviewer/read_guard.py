"""The read tools a Claude session may get (MODEL-9): Read, Grep and Glob, inside one folder."""

import logging
import os
import re
from pathlib import Path
from typing import Any

from claude_agent_sdk import HookContext, HookInput, HookJSONOutput

from interviewer.logs import log_event

# Each tool with its input that is a path. Without one, Grep and Glob search the current folder.
READ_TOOLS = {"Read": "file_path", "Grep": "path", "Glob": "path"}
# What Claude Code itself uses to give an answer in the form of a schema. It reads nothing.
ANSWER_TOOL = "StructuredOutput"
# A Glob pattern can hold a path of its own: a full one, "~" or a drive, also within {a,b}.
_LEAVES_FOLDER = re.compile(r"\.\.|:|(^|[{,])\s*[/\\~]")


class ReadGuard:
    """Asked by Claude Code before each use of a tool. Whatever is not known to be safe is denied.

    The folder must be a real path, so without links in it.
    """

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    async def __call__(
        self, call: HookInput, tool_use_id: str | None, context: HookContext
    ) -> HookJSONOutput:
        assert call["hook_event_name"] == "PreToolUse"
        tool = call["tool_name"]
        if tool == ANSWER_TOOL:
            return {}
        checked = self.check(tool, call["tool_input"])
        if checked is None:
            log_event(logging.WARNING, "model.tool.refused", tool=tool)
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": (
                        f"Only {', '.join(READ_TOOLS)} may be used, and only inside the current "
                        "folder. Use paths relative to it."
                    ),
                }
            }
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "allow",
                "updatedInput": checked,
            }
        }

    def check(self, tool: str, given: dict[str, Any]) -> dict[str, Any] | None:
        """The input to use the tool with, or None if it may not be used.

        The path in it is always the full one that was checked, so that Claude Code cannot read
        it in another way, such as "~" as the home folder.
        """
        if tool not in READ_TOOLS:
            return None
        name = READ_TOOLS[tool]
        path = given.get(name) or "."
        if not isinstance(path, str) or "\0" in path:
            return None
        if tool == "Glob" and _LEAVES_FOLDER.search(str(given.get("pattern", ""))):
            return None
        # First without looking at the disk: on Windows, \\server\share would call that server.
        full = Path(os.path.normpath(self._folder / path))
        if not full.is_relative_to(self._folder):
            return None
        if not full.resolve().is_relative_to(self._folder):
            return None
        return {**given, name: str(full)}
