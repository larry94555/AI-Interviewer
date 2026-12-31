"""A ``ModelClient`` that plays back scripted answers, so tests never call Claude."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI

from interviewer.config import load_config
from interviewer.model import Reply, UnusableAnswer
from interviewer.model_config import load_model_config
from interviewer.server import create_app
from interviewer.usage import CappedModelClient

# A list is text, streamed piece by piece; a dict is structured output. The error is raised after
# the lookups, as when Claude Code gives up on the form of an answer.
ScriptedAnswer = list[str] | dict[str, Any] | UnusableAnswer


class FakeModelClient:
    """Each role has its own script, so roles that run side by side don't take each other's."""

    def __init__(
        self,
        script: Mapping[str, Sequence[ScriptedAnswer]],
        delay: float = 0,
        lookups: int = 0,
    ) -> None:
        self.delay = delay  # seconds before each piece of an answer
        self.lookups = lookups  # of each answer in a session with a folder, one after the other
        self._answers = {role: iter(answers) for role, answers in script.items()}
        self.read_folders: list[Path | None] = []  # one for each session
        self.system_prompts: list[str] = []  # one for each session
        self.prompts: list[tuple[str, str]] = []  # (role, prompt), in the order they were sent

    @asynccontextmanager
    async def open_session(
        self,
        role: str,
        system_prompt: str,
        schema: dict[str, Any] | None = None,
        read_folder: Path | None = None,
        before_call: Callable[[bool], Awaitable[object]] | None = None,
    ) -> AsyncIterator["FakeModelSession"]:
        self.read_folders.append(read_folder)
        self.system_prompts.append(system_prompt)
        session = FakeModelSession(self, role, structured=schema is not None)
        session.lookups = self.lookups if read_folder else 0
        session.before_call = before_call
        try:
            yield session
        finally:
            session.closed = True

    def next_answer(self, role: str, prompt: str) -> ScriptedAnswer:
        self.prompts.append((role, prompt))
        answer = next(self._answers.get(role, iter(())), None)
        assert answer is not None, f"no scripted answer left for {role}, prompt {prompt!r}"
        return answer


class FakeModelSession:
    def __init__(self, client: FakeModelClient, role: str, structured: bool) -> None:
        self._client = client
        self._role = role
        self._structured = structured
        self._running = False
        self._interrupted = False
        self.closed = False
        self.lookups = 0
        self.before_call: Callable[[bool], Awaitable[object]] | None = None

    async def send(self, prompt: str) -> AsyncIterator[str | Reply]:
        assert not self.closed, "the session is closed"
        assert not self._running, "the previous answer was not read to its end"
        answer = self._client.next_answer(self._role, prompt)
        assert isinstance(answer, dict | UnusableAnswer) == self._structured, (
            f"{self._role}: script a dict for a session with a schema, a list of text without"
        )
        self._running, self._interrupted = True, False
        for _ in range(self.lookups):
            await self._wait()
            if self.before_call:
                await self.before_call(False)
        if isinstance(answer, UnusableAnswer):
            await self._wait()
            self._running = False
            raise UnusableAnswer(str(answer), answer.usage, self.lookups)
        text = ""
        for piece in answer if isinstance(answer, list) else []:
            await self._wait()
            if self._interrupted:
                break
            text += piece
            yield piece
        await self._wait()
        self._running = False
        if self._interrupted:
            yield Reply(text, interrupted=True)
        else:
            yield Reply(
                text, data=answer if isinstance(answer, dict) else None, lookups=self.lookups
            )

    async def _wait(self) -> None:
        await asyncio.sleep(self._client.delay)  # let other tasks run, as waiting for Claude would
        assert not self.closed, "the session is closed"

    async def interrupt(self) -> None:
        self._interrupted = self._running


def fake_app(client: FakeModelClient | None = None) -> FastAPI:
    """The app's server with the settings of the test, and this client instead of Claude's."""
    config = load_config()
    models = load_model_config(Path.cwd())
    calls_file = config.settings.calls_file

    def new_client() -> CappedModelClient:
        return CappedModelClient(client or FakeModelClient({}), models, calls_file)

    return create_app(config.settings, models, new_client)
