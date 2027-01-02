"""Speculative questions (ASK-7): Claude's next turn, prepared while the user may still go on.

When a user who speaks is silent for a moment, Claude already gets what they have said, and grades
it and writes the next question as always. If that turns out to be the whole answer, the turn is
there at once. If not, nobody ever sees it, and Claude gets the whole answer.
"""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from typing import Literal

from interviewer.ask import Asked, Exchange, Interviewer
from interviewer.logs import log_event
from interviewer.model import ModelSession, UnusableAnswer

# Each one that is not used costs a call, so a user who often stops to think gets no more.
MAX_DRAFTS = 3  # for each question


async def interrupt(session: ModelSession, event: str) -> None:
    """If it cannot be stopped, what it still writes is only not used. ``event``: to log that."""
    try:
        await session.interrupt()
    except Exception as error:
        log_event(logging.ERROR, event, error=type(error).__name__)


class Draft:
    """One prepared turn. It begins at once, after the one ``before`` it is stopped."""

    def __init__(
        self,
        session: ModelSession,
        interviewer: Interviewer,
        exchanges: Sequence[Exchange],
        turn: AsyncGenerator[str | Asked],
        before: "Draft | None" = None,
    ) -> None:
        """``turn``: what the interviewer says after these ``exchanges``, not begun yet."""
        self.exchanges = list(exchanges)
        self.number: int = before.number + 1 if before else 1
        self._session = session
        self._interviewer = interviewer
        self._turn = turn
        self._before = before
        self._items: asyncio.Queue[str | Asked | Exception] = asyncio.Queue()
        self._started = time.perf_counter()
        self._begun = False
        self._dropped = False
        self._error: Exception | None = None
        self._task = asyncio.create_task(self._read())

    @property
    def broken(self) -> bool:
        """Whether the session may not be able to go on."""
        return self._error is not None and not isinstance(self._error, UnusableAnswer)

    @property
    def failed(self) -> bool:
        return self._error is not None

    async def _read(self) -> None:
        try:
            if self._before:
                await self._before.drop("went on")
                if self._before.broken and self._before._error:
                    raise self._before._error
            if self._dropped:
                return
            self._begun = True
            async with aclosing(self._turn) as turn:
                async for item in turn:
                    self._items.put_nowait(item)
            if not self._dropped:
                log_event(logging.INFO, "speculate.prepared", seconds=self._seconds())
        except Exception as error:  # for the one who wants the turn, if anybody does
            self._error = error
            self._items.put_nowait(error)

    async def stream(self) -> AsyncGenerator[str | Asked]:
        """The turn, as the interviewer gives it: what is there already at once."""
        # How long the user would have waited for it without the draft, at least.
        log_event(logging.INFO, "speculate.hit", ready=self._task.done(), seconds=self._seconds())
        while True:
            item = await self._items.get()
            if isinstance(item, Exception):
                raise item
            yield item
            if isinstance(item, Asked):
                return

    async def drop(self, reason: Literal["went on", "other answer", "time is up"]) -> None:
        """It is not used. Returns once Claude has stopped writing it."""
        self._dropped = True
        if not self._task.done():
            await interrupt(self._session, "speculate.claude_goes_on")
            await self._task
        if self._begun and not self.broken:
            self._interviewer.last_was_not_shown()
        log_event(
            logging.INFO,
            "speculate.miss",
            reason="failed" if self._error else reason,
            seconds=self._seconds(),
        )

    async def close(self) -> None:
        """Leave it as it is, because the session is about to be closed."""
        if self._before:
            await self._before.close()
        self._task.cancel()
        await asyncio.wait({self._task})

    def _seconds(self) -> float:
        return round(time.perf_counter() - self._started, 3)
