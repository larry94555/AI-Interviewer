"""Usage caps: counts every Claude call and stops before one that would go over a cap."""

import logging
import sqlite3
from collections import Counter
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, closing, contextmanager
from datetime import date
from pathlib import Path
from typing import Any

from interviewer.config import ConfigError
from interviewer.logs import log_event
from interviewer.model import ModelClient, ModelSession, Reply
from interviewer.model_config import ALL_MODELS, Cap, ModelConfig


class CapReached(Exception):
    """The next Claude call would go over a cap. The message is written for the user."""


class CappedModelClient:
    """A ``ModelClient`` that counts each prompt before it passes it on to the real one.

    One client is one run: its run count starts at 0 and ends with it.
    """

    def __init__(self, client: ModelClient, config: ModelConfig, calls_file: Path) -> None:
        self._client = client
        self._config = config
        self._calls_file = calls_file
        self._run: Counter[str] = Counter()  # model -> calls

    @asynccontextmanager
    async def open_session(
        self, role: str, system_prompt: str, schema: dict[str, Any] | None = None
    ) -> AsyncIterator["_CappedSession"]:
        model = self._config.model_for(role)
        async with self._client.open_session(role, system_prompt, schema) as session:
            yield _CappedSession(self, session, model)

    def count_call(self, model: str) -> None:
        """Count a call that is about to start, or raise ``CapReached`` and count nothing."""
        # Checked and counted in one transaction, so two runs at once can't both take the last call.
        today = date.today()
        with _calls_on(today, self._calls_file) as (db, day):
            for cap in self._config.caps:
                self._check(cap, model, self._run if cap.period == "run" else day)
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

    def send(self, prompt: str) -> AsyncIterator[str | Reply]:
        self._client.count_call(self._model)
        return self._session.send(prompt)

    async def interrupt(self) -> None:
        await self._session.interrupt()


def calls_today(calls_file: Path) -> Counter[str]:
    """Model -> Claude calls made today, by every run."""
    with _calls_on(date.today(), calls_file) as (_, calls):
        return calls


@contextmanager
def _calls_on(day: date, file: Path) -> Iterator[tuple[sqlite3.Connection, Counter[str]]]:
    """The calls of a day, with the file locked until the block ends. An error undoes changes."""
    try:
        with closing(sqlite3.connect(file, isolation_level=None)) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE IF NOT EXISTS calls "
                "(day TEXT, model TEXT, count INTEGER, PRIMARY KEY (day, model))"
            )
            rows = db.execute("SELECT model, count FROM calls WHERE day = ?", (day.isoformat(),))
            yield db, Counter(dict(rows.fetchall()))
            db.execute("COMMIT")
    except sqlite3.Error as error:
        raise ConfigError(f"cannot use the Claude call counts in {file}: {error}") from error
