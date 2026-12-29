"""The chat of the page with Claude. A plain conversation for now: the interview comes with R40."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack

from interviewer.config import ConfigError
from interviewer.logs import log_event
from interviewer.model import ModelClient, ModelError, ModelSession
from interviewer.protocol import End, Error, ServerMessage, Text
from interviewer.usage import CapReached

SYSTEM_PROMPT = (
    "You chat with the user of an app that will interview people about code and documents. The "
    "interview is not built yet, so just talk with the user. Keep it short unless asked for more, "
    "and write plain text: the chat shows Markdown as it is."
)
STARTS_OVER = "The conversation starts over: Claude does not know what was said above."


class Chat:
    """One conversation. It ends when the page is closed, and nothing of it is saved."""

    def __init__(self, client: ModelClient) -> None:
        self._client = client
        self._session: ModelSession | None = None  # opened by the first message
        self._opened = AsyncExitStack()
        self._closing = False
        self.ended = False  # the page is gone: answer nothing more

    async def answer(self, text: str, send: Callable[[ServerMessage], Awaitable[None]]) -> None:
        """Send the answer piece by piece, then ``End``, or else ``Error``."""
        start = time.perf_counter()
        error_kind: str | None = "stopped"  # unless it ends in another way
        try:
            if self._session is None:
                opening = self._client.open_session("interviewer", SYSTEM_PROMPT)
                self._session = await self._opened.enter_async_context(opening)
            async for item in self._session.send(text):
                if isinstance(item, str):
                    await send(Text(text=item))
            error_kind = None
            await send(End())
        except (CapReached, ConfigError) as error:  # before the call, so the session is as it was
            error_kind = type(error).__name__
            await send(Error(message=str(error)))
        except ModelError as error:
            error_kind = type(error).__name__
            await self.close()  # it may not be able to go on
            await send(Error(message=f"{error}\n{STARTS_OVER}"))
        finally:
            log_event(
                logging.ERROR if error_kind else logging.INFO,
                "chat.answer",
                seconds=round(time.perf_counter() - start, 3),
                error=error_kind,
            )

    def end(self, answering: asyncio.Task[None]) -> None:
        """Stop the task that uses this chat, but never break off the closing of a session.

        A cancel would do that, also a second one while the first is being handled. So a task that
        is closing one goes on until that is done, and then has to look at ``ended``.
        """
        self.ended = True
        if not self._closing and not answering.cancelling():
            answering.cancel()

    async def close(self) -> None:
        self._session = None
        self._closing = True
        try:
            await self._opened.aclose()
        finally:
            self._closing = False
