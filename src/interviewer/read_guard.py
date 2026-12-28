"""The read tools a Claude session may get (MODEL-9): Read, Grep and Glob, inside one folder."""

import asyncio
import logging
import os
import re
from collections.abc import Awaitable, Callable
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


# One answer may take this many calls to the model. Then a lookup is refused with the request to
# answer now. The Agent SDK ends an answer that still goes on at MAX_CALLS.
CALLS_WITH_LOOKUPS = 10
MAX_CALLS = 15


class ReadGuard:
    """Asked by Claude Code before each use of a tool. Whatever is not known to be safe is denied.

    It also keeps count of the calls to the model that the lookups of an answer lead to.
    """

    def __init__(
        self, folder: Path, before_call: Callable[[bool], Awaitable[object]] | None
    ) -> None:
        self.folder = folder.resolve()
        self._before_call = before_call
        self._counting = asyncio.Lock()
        self.new_answer()

    def new_answer(self) -> None:
        self.lookups = 0
        self.error: Exception | None = None  # from before_call: the answer must end with it
        self._calls = 0  # that have started
        self._announced = 1  # to before_call; the first was counted with the prompt

    async def call_started(self) -> None:
        """Also counts a call that no use of a tool announced, such as after an unknown tool."""
        self._calls += 1
        await self._announce(self._calls, started=True)

    async def _announce(self, calls: int, started: bool) -> None:
        async with self._counting:  # tools can be used side by side; one call follows them all
            while self._announced < calls and self.error is None:
                try:
                    if self._before_call:
                        await self._before_call(started)
                except Exception as error:
                    self.error = error
                self._announced += 1

    async def __call__(
        self, call: HookInput, tool_use_id: str | None, context: HookContext
    ) -> HookJSONOutput:
        assert call["hook_event_name"] == "PreToolUse"
        tool = call["tool_name"]
        if tool != ANSWER_TOOL:
            await self._announce(self._calls + 1, started=False)
        if self.error:
            return {"continue_": False, "stopReason": "No further call may be made."}
        if tool == ANSWER_TOOL:
            return {}
        if self._calls >= CALLS_WITH_LOOKUPS:
            return self._refuse(tool, "No more lookups for this answer. Give it now.")
        checked = self.check(tool, call["tool_input"])
        if checked is None:
            return self._refuse(
                tool,
                f"Only {', '.join(READ_TOOLS)} may be used, and only inside the current folder. "
                "Use paths relative to it.",
            )
        self.lookups += 1
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "allow",
                "updatedInput": checked,
            }
        }

    def _refuse(self, tool: str, reason: str) -> HookJSONOutput:
        log_event(logging.WARNING, "model.tool.refused", tool=tool)
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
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
        full = Path(os.path.normpath(self.folder / path))
        if not full.is_relative_to(self.folder):
            return None
        real = full.resolve()
        return {**given, name: str(real)} if real.is_relative_to(self.folder) else None
