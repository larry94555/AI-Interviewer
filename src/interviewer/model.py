"""The one way the app talks to Claude. Tests use ``FakeModelClient`` (tests/fake_model.py)."""

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class Reply:
    """What a call ended with; always the last item of its stream."""

    text: str = ""  # everything that was streamed
    data: dict[str, Any] | None = None  # the structured output, when the session has a schema
    interrupted: bool = False  # cut short by ``interrupt``: text is partial and data is None


class ModelSession(Protocol):
    """One conversation: each prompt is answered with the earlier ones in mind."""

    def send(self, prompt: str) -> AsyncIterator[str | Reply]:
        """Stream the answer: pieces of text as they arrive, then one ``Reply``.

        A session with a schema streams no text, only the ``Reply``. Read each stream to its
        end, also after an interrupt, before sending the next prompt.
        """
        ...

    async def interrupt(self) -> None:
        """Stop the running answer; its stream then ends early. Does nothing when idle."""
        ...


class ModelClient(Protocol):
    def open_session(
        self, role: str, system_prompt: str, schema: dict[str, Any] | None = None
    ) -> AbstractAsyncContextManager[ModelSession]:
        """Start a conversation for a role such as ``interviewer``; leaving the block closes it.

        With a JSON schema, every answer in the session is structured output. The schema is set
        here and not per prompt because the Agent SDK fixes it when a session starts.
        """
        ...
