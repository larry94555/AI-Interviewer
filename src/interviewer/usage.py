"""Usage caps: counts every Claude call and stops before one that would go over a cap."""

import asyncio
import logging
import sqlite3
import time
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, closing, contextmanager
from datetime import date
from pathlib import Path
from typing import Any

from interviewer.config import ConfigError
from interviewer.logs import log_event
from interviewer.model import ModelClient, ModelSession, Reply
from interviewer.model_config import ALL_MODELS, Cap, ModelConfig

LOCK_WAIT_S = 5.0  # how long to wait for another run that is using the count file
LOCK_RETRY_S = 0.02


class CapReached(Exception):
    """The next Claude call would go over a cap. The message is written for the user."""


class CountsBusy(ConfigError):
    """Another run is using the count file right now."""


class CappedModelClient:
    """A ``ModelClient`` that counts each call before the real one makes it.

    That is one for each prompt, and one more each time Claude goes on after looking something up.

    One client is one run: its run count starts at 0 and ends with it.
    """

    def __init__(self, client: ModelClient, config: ModelConfig, calls_file: Path) -> None:
        self._client = client
        self._config = config
        self._calls_file = calls_file
        self._run: Counter[str] = Counter()  # model -> calls

    @asynccontextmanager
    async def open_session(
        self,
        role: str,
        system_prompt: str,
        schema: dict[str, Any] | None = None,
        read_folder: Path | None = None,
        before_call: Callable[[bool], Awaitable[object]] | None = None,
    ) -> AsyncIterator["_CappedSession"]:
        model = self._config.model_for(role)

        async def count_further_call(started: bool) -> None:
            await capped.count(started)
            if before_call:
                await before_call(started)

        opening = self._client.open_session(
            role, system_prompt, schema, read_folder, count_further_call
        )
        async with opening as session:
            capped = _CappedSession(self, session, model)
            try:
                yield capped
            finally:
                capped.closed = True

    def count_call(self, model: str, started: bool = False) -> None:
        """Count a call that is about to start, or raise ``CapReached`` and count nothing.

        One that has already started is counted in any case, also if that goes over the cap.

        Raises ``CountsBusy`` at once, without waiting, so that the event loop is never held up.
        """
        # Checked and counted in one transaction, so two runs at once can't both take the last call.
        today = date.today()
        over: CapReached | None = None
        with _calls_on(today, self._calls_file, wait_s=0) as (db, day):
            for cap in self._config.caps:
                try:
                    self._check(cap, model, self._run if cap.period == "run" else day)
                except CapReached as error:
                    if not started:
                        raise
                    over = over or error
            db.execute(
                "INSERT INTO calls VALUES (?, ?, 1) "
                "ON CONFLICT (day, model) DO UPDATE SET count = count + 1",
                (today.isoformat(), model),
            )
        self._run[model] += 1
        log_event(
            logging.INFO,
            "model.cap.count",
            model=model,
            run=self._run.total(),
            day=day.total() + 1,
        )
        if over:
            raise over

    def _check(self, cap: Cap, model: str, calls: Counter[str]) -> None:
        if cap.model not in (ALL_MODELS, model):
            return
        used = calls.total() if cap.model == ALL_MODELS else calls[model]
        if used < cap.limit:
            return
        log_event(
            logging.ERROR,
            "model.cap.reached",
            model=model,
            cap=f"{cap.model} per {cap.period}",
            limit=cap.limit,
            used=used,
        )
        resume = "start a new run" if cap.period == "run" else "go on tomorrow"
        raise CapReached(
            f"Stopped before the next Claude call: {cap} is reached ({used} made). To go on, "
            f"raise {cap.model} under [caps.{cap.period}] in {self._config.models_file} and run "
            f"again, or {resume}."
        )


class _CappedSession:
    def __init__(self, client: CappedModelClient, session: ModelSession, model: str) -> None:
        self._client = client
        self._session = session
        self._model = model
        self._waiting = False  # for the count file; the call itself has not started
        self._interrupted = False  # while waiting
        self.closed = False

    async def send(self, prompt: str) -> AsyncIterator[str | Reply]:
        # Runs when the stream is first read, which is also when the real call starts.
        self._waiting, self._interrupted = True, False
        try:
            counted = await self.count()
        finally:
            self._waiting = False
        if not counted:
            yield Reply(interrupted=True)
            return
        async for item in self._session.send(prompt):
            yield item

    async def count(self, started: bool = False) -> bool:
        """Count the call, waiting for the file if needed. False if interrupted before that."""
        give_up = time.monotonic() + LOCK_WAIT_S
        while not self._interrupted:
            if self.closed:  # also when it closed during the wait: nothing may be counted then
                raise RuntimeError("the session is closed")
            try:
                self._client.count_call(self._model, started)
                return True
            except CountsBusy:
                if time.monotonic() >= give_up:
                    raise
            await asyncio.sleep(LOCK_RETRY_S)
        return False

    async def interrupt(self) -> None:
        if self._waiting:
            self._interrupted = True
        else:
            await self._session.interrupt()


def calls_today(calls_file: Path) -> Counter[str]:
    """Model -> Claude calls made today, by every run."""
    with _calls_on(date.today(), calls_file, LOCK_WAIT_S) as (_, calls):
        return calls


@contextmanager
def _calls_on(
    day: date, file: Path, wait_s: float
) -> Iterator[tuple[sqlite3.Connection, Counter[str]]]:
    """The calls of a day, with the file locked until the block ends. An error undoes changes."""
    try:
        with closing(sqlite3.connect(file, timeout=wait_s, isolation_level=None)) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE IF NOT EXISTS calls "
                "(day TEXT, model TEXT, count INTEGER, PRIMARY KEY (day, model))"
            )
            rows = db.execute("SELECT model, count FROM calls WHERE day = ?", (day.isoformat(),))
            yield db, Counter(dict(rows.fetchall()))
            db.execute("COMMIT")
    except sqlite3.Error as error:
        busy = getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_BUSY
        raise (CountsBusy if busy else ConfigError)(
            f"cannot use the Claude call counts in {file}: {error}"
        ) from error
