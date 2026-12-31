"""The one way the app talks to Claude. Tests use ``FakeModelClient`` (tests/fake_model.py)."""

from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


class ModelError(Exception):
    """Claude could not be reached or did not answer. The message is written for the user."""


class UnusableAnswer(ModelError):
    """Claude did answer, but never in a way that the app can use. Another model might."""

    def __init__(self, message: str, usage: Counter[str] | None = None, lookups: int = 0) -> None:
        super().__init__(message)
        # As in ``Reply``, of a call that ended with this error instead of one.
        self.usage = usage or Counter()
        self.lookups = lookups


@dataclass(frozen=True)
class Reply:
    """What a call ended with; always the last item of its stream."""

    text: str = ""  # everything that was streamed
    data: dict[str, Any] | None = None  # the structured output, when the session has a schema
    interrupted: bool = False  # stopped by ``interrupt``: text may be partial, data is None
    lookups: int = 0  # how often a tool was used to read in the folder of the session
    usage: Counter[str] = field(default_factory=Counter, compare=False)  # kind of token -> tokens


class ModelSession(Protocol):
    """One conversation: each prompt is answered with the earlier ones in mind."""

    def send(self, prompt: str) -> AsyncIterator[str | Reply]:
        """Stream the answer: pieces of text as they arrive, then one ``Reply``.

        A session with a schema streams no text, only the ``Reply``. The ``Reply`` ends the
        call: read up to it, also after an interrupt, before sending the next prompt. Closing
        the session ends a running call without one; reading its stream further is an error.
        Raises ``ModelError`` when Claude does not answer. After an ``UnusableAnswer`` the session
        can be used again.
        """
        ...

    async def interrupt(self) -> None:
        """Stop the running answer. Does nothing when idle.

        A call runs until its ``Reply`` is read. An interrupt before that always counts, even
        when all the text had already arrived: the ``Reply`` then has ``interrupted`` set.
        """
        ...


class ModelClient(Protocol):
    def open_session(
        self,
        role: str,
        system_prompt: str,
        schema: dict[str, Any] | None = None,
        read_folder: Path | None = None,
        before_call: Callable[[bool], Awaitable[object]] | None = None,
    ) -> AbstractAsyncContextManager[ModelSession]:
        """Start a conversation for a role such as ``interviewer``; leaving the block closes it.

        With a JSON schema, every answer in the session is structured output. The schema is set
        here and not per prompt because the Agent SDK fixes it when a session starts.

        With a folder, Claude may look things up in the files inside it while it answers, and
        nowhere else. Without one it has no tools at all. It can never write or run anything.

        After a lookup the model is called again, so one answer can take several calls.
        ``before_call`` is awaited for each one after the first, before it starts, with False. If
        that was not possible, it is awaited with True as soon as the call has started. An error it
        raises ends the answer, and ``send`` raises it.
        """
        ...
