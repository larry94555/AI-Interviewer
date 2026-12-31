"""The real ``ModelClient``: the Claude Agent SDK, signed in with the user's own Claude plan.

The SDK runs the Claude Code program that comes with it, and that program signs in by itself. This
app never reads, stores or passes on a credential; it only looks at which kind is in use.
"""

import logging
import os
import time
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    HookMatcher,
    ResultMessage,
    StreamEvent,
)

from interviewer.logs import log_event
from interviewer.model import ModelError, Reply, UnusableAnswer
from interviewer.model_config import ModelConfig
from interviewer.read_guard import MAX_CALLS, READ_TOOLS, ReadGuard

_USAGE = (
    "input_tokens",
    "output_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
)


# Documented at https://code.claude.com/docs/en/env-vars
_CLAUDE_CODE_ENV = {
    # Don't add the user's saved Claude Code memory to the prompt.
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    # A CLAUDE.md in the content is something to read, never instructions.
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
    # No calls of its own to name the session: the usage caps would not see them.
    "CLAUDE_CODE_DISABLE_TERMINAL_TITLE": "1",
    # Never switch to another model by itself: that would go around the model gate.
    "CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK": "1",
    "CLAUDE_CODE_DISABLE_MODEL_ACCESS_FALLBACK": "1",
}


class AgentSdkClient:
    """Use it inside ``CappedModelClient``, so that every call is counted."""

    def __init__(self, config: ModelConfig) -> None:
        self._config = config

    @asynccontextmanager
    async def open_session(
        self,
        role: str,
        system_prompt: str,
        schema: dict[str, Any] | None = None,
        read_folder: Path | None = None,
        before_call: Callable[[bool], Awaitable[object]] | None = None,
    ) -> AsyncIterator["_AgentSdkSession"]:
        model = self._config.model_for(role)
        _check_address()
        start = time.perf_counter()
        guard = ReadGuard(read_folder, before_call) if read_folder else None
        client = ClaudeSDKClient(_options(model, system_prompt, schema, guard))
        try:
            try:
                await client.connect()
                info = await client.get_server_info()
            except Exception as error:  # the SDK raises plain ones too, such as for a timeout
                name = type(error).__name__
                log_event(logging.ERROR, "model.connect.failed", role=role, error=name)
                raise ModelError(f"cannot start Claude Code: {error}") from error
            _check_sign_in(info)
            session = _AgentSdkSession(client, role, model, schema is not None, guard)
            log_event(
                logging.INFO, "model.session.open", role=role, model=model, seconds=_since(start)
            )
            opened = time.perf_counter()
            try:
                yield session
            finally:
                session.closed = True
                log_event(
                    logging.INFO,
                    "model.session.close",
                    role=role,
                    model=model,
                    seconds=_since(opened),
                    calls=session.calls,
                )
        finally:
            await client.disconnect()


def _options(
    model: str, system_prompt: str, schema: dict[str, Any] | None, guard: ReadGuard | None
) -> ClaudeAgentOptions:
    """Claude Code as a plain model: nothing taken from the user's own setup, and no tools.

    With a guard it gets the read tools, in the guard's folder, and the guard checks each use.
    """
    options = ClaudeAgentOptions(
        model=model,
        system_prompt=system_prompt,
        output_format={"type": "json_schema", "schema": schema} if schema is not None else None,
        include_partial_messages=True,
        tools=[],
        strict_mcp_config=True,  # no MCP servers
        setting_sources=[],  # no settings files, hooks or CLAUDE.md
        env=_CLAUDE_CODE_ENV,
        verbatim_prompts=True,  # "@file" and "/command" in a prompt are only text
        extra_args={"no-session-persistence": None},  # conversations are not saved on disk
    )
    if guard:
        options.cwd = guard.folder
        options.tools = list(READ_TOOLS)
        options.permission_mode = "dontAsk"  # what the guard does not allow is denied
        # "block": a guard that fails allows nothing.
        options.hooks = {"PreToolUse": [HookMatcher(hooks=[guard], on_failure="block")]}
        options.max_turns = MAX_CALLS
    return options


def _check_address() -> None:
    """Refuse a gateway: Claude Code can't tell whose account pays for what is behind it."""
    for variable in ("ANTHROPIC_BASE_URL", "ANTHROPIC_UNIX_SOCKET"):
        if os.environ.get(variable):
            log_event(logging.ERROR, "model.sign_in.refused", variable=variable)
            raise ModelError(
                f"{variable} is set, so Claude Code would send your questions to another "
                "address. This app only runs on your own Claude plan. Remove that environment "
                "variable and try again."
            )


def _check_sign_in(info: dict[str, Any] | None) -> None:
    """Refuse, before any prompt is sent, everything but a Claude plan: never an API key."""
    account = (info or {}).get("account") or {}
    key = account.get("apiKeySource")
    token = account.get("tokenSource")
    provider = account.get("apiProvider")
    if provider != "firstParty":
        problem = f"Claude Code is set up to use {provider or 'an unknown provider'}"
    elif key:
        problem = f"Claude Code would use an API key ({key})"
    elif token == "CLAUDE_CODE_OAUTH_TOKEN":  # made for a plan by `claude setup-token`
        return
    elif token not in (None, "none", "claude.ai"):  # even when a plan is signed in as well
        problem = f"Claude Code would use {token}"
    elif token != "none" and account.get("subscriptionType"):
        return
    else:
        problem = "Claude Code is not signed in with a Claude plan"
    log_event(logging.ERROR, "model.sign_in.refused", provider=provider, api_key=key, token=token)
    raise ModelError(
        f"{problem}. This app only runs on your own Claude plan. Remove any ANTHROPIC_* and "
        "CLAUDE_CODE_USE_* environment variables, run `claude auth login`, and try again."
    )


class _AgentSdkSession:
    def __init__(
        self,
        client: ClaudeSDKClient,
        role: str,
        model: str,
        structured: bool,
        guard: ReadGuard | None,
    ) -> None:
        self._client = client
        self._role = role
        self._model = model
        self._structured = structured
        self._guard = guard
        self._running = False
        self._interrupted_at: float | None = None
        self.calls = 0
        self.closed = False

    async def send(self, prompt: str) -> AsyncIterator[str | Reply]:
        if self.closed:
            raise RuntimeError("the session is closed")
        if self._running:
            raise RuntimeError("the previous answer was not read to its end")
        self._running, self._interrupted_at = True, None
        self.calls += 1
        if self._guard:
            self._guard.new_answer()
        start = time.perf_counter()
        self._log("start")
        text = ""
        first = True
        error_kind = None
        result = None
        try:
            await self._client.query(prompt)
            async for message in self._client.receive_response():
                if self.closed:  # what had already arrived may not be read any more
                    break
                if self._guard and isinstance(message, StreamEvent):
                    if message.event.get("type") == "message_start":
                        await self._guard.call_started()
                    if self._guard.error:  # else it goes on by itself until it is closed
                        await self._client.interrupt()
                        break
                if isinstance(message, StreamEvent):
                    if self._interrupted_at is not None:
                        continue  # only the result still matters
                    delta = message.event.get("delta", {})
                    if delta.get("type") not in ("text_delta", "input_json_delta"):
                        continue  # thinking, or not a piece of the answer
                    if first:
                        first = False
                        self._log("first_token", seconds=_since(start))
                    if delta["type"] == "text_delta" and not self._structured:
                        text += delta["text"]
                        yield delta["text"]
                elif isinstance(message, AssistantMessage):
                    error_kind = message.error or error_kind
                elif isinstance(message, ResultMessage):
                    result = message
        except Exception as error:  # as in open_session
            if self.closed:
                raise RuntimeError("the session is closed") from error
            self._log("end", logging.ERROR, seconds=_since(start), error=type(error).__name__)
            raise ModelError(f"Claude Code stopped working: {error}") from error
        if self.closed:
            raise RuntimeError("the session is closed")
        if self._guard and self._guard.error:
            stopped_by = self._guard.error
            name = type(stopped_by).__name__
            self._log("end", logging.ERROR, seconds=_since(start), error=name)
            raise stopped_by
        if result is None:
            self._log("end", logging.ERROR, seconds=_since(start), error="no_result")
            raise ModelError("the Claude session ended before the answer was complete")
        self._running = False
        self._log_result(result, start, error_kind)
        # What this call used; the session's running total is in model_usage.
        usage = Counter({name: (result.usage or {}).get(name) or 0 for name in _USAGE})
        lookups = self._guard.lookups if self._guard else 0
        if self._interrupted_at is not None:
            yield Reply(text, interrupted=True, usage=usage)
        elif result.is_error:
            reason = result.result or "; ".join(result.errors or []) or result.subtype
            if result.subtype == "error_max_structured_output_retries":
                raise UnusableAnswer(f"Claude did not answer: {reason}", usage, lookups)
            raise ModelError(f"Claude did not answer: {reason}")
        elif self._structured and not isinstance(result.structured_output, dict):
            problem = "Claude did not answer in the form that was asked for"
            raise UnusableAnswer(problem, usage, lookups)
        else:
            data = result.structured_output if self._structured else None
            yield Reply(text, data=data, lookups=lookups, usage=usage)

    async def interrupt(self) -> None:
        if self._running and not self.closed:
            if self._interrupted_at is None:
                self._interrupted_at = time.perf_counter()
            await self._client.interrupt()

    def _log_result(self, result: ResultMessage, start: float, error_kind: str | None) -> None:
        interrupted = False
        if self._interrupted_at is not None:
            interrupted = True
            # "success" means that the answer was already complete when the interrupt arrived.
            self._log("interrupted", seconds=_since(self._interrupted_at), result=result.subtype)
        failed = result.is_error and not interrupted
        fields: dict[str, object] = {
            "seconds": _since(start),
            "interrupted": interrupted,
            "usage": {name: (result.usage or {}).get(name) for name in _USAGE},
            "models_used": list(result.model_usage or {}),
        }
        if failed:
            fields |= {"error": error_kind or result.subtype, "status": result.api_error_status}
        self._log("end", logging.ERROR if failed else logging.INFO, **fields)

    def _log(self, event: str, level: int = logging.INFO, **fields: object) -> None:
        log_event(level, f"model.call.{event}", role=self._role, model=self._model, **fields)


def _since(start: float) -> float:
    # perf_counter, not monotonic: on Windows, monotonic moves in steps of 16 ms.
    return round(time.perf_counter() - start, 3)
