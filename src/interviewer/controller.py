"""The interview in the chat of the page (FLOW-8): the loop and the clock.

The policy chooses what to ask about, Claude asks and grades, and all that is said is saved before
the interview goes on.
"""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterator
from contextlib import AsyncExitStack, aclosing, contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import partial
from typing import Literal

from interviewer.accuracy import ScoringSnapshot
from interviewer.ask import (
    PROMPTS_VERSION,
    ROLE,
    SILENCE_SECONDS,
    Asked,
    Exchange,
    Interviewer,
    Listener,
    claim_sources,
    system_prompt,
)
from interviewer.config import SETTINGS, ConfigError, Settings, load_config
from interviewer.ingest import ContentError
from interviewer.interview_store import (
    EndReason,
    Interview,
    InterviewError,
    Kind,
    create_interview,
)
from interviewer.logs import log_event
from interviewer.model import ModelClient, ModelError
from interviewer.model_config import ModelConfig
from interviewer.policy import POLICIES, PolicyRun
from interviewer.protocol import (
    End,
    Error,
    Finish,
    Note,
    Retry,
    ServerMessage,
    Start,
    State,
    Text,
    Typing,
)
from interviewer.tree import TreeError
from interviewer.usage import CapReached

MINUTE = 60.0  # seconds
# 25 questions in 30 minutes: the low end of FLOW-8, because follow ups take time too.
MINUTES_PER_QUESTION = 1.2

_WHY: dict[EndReason, str] = {
    "target": "Every topic that it could reach is covered.",
    "time": "The time is up.",
    "user": "You ended it.",
}

Send = Callable[[ServerMessage], Awaitable[None]]


class Controller:
    """The interviews of one page, one after the other.

    ``run`` holds them in one task, because the Agent SDK wants a session closed in the task that
    opened it. Meanwhile the messages of the page come in through ``take``.
    """

    def __init__(
        self,
        settings: Settings,
        models: ModelConfig,
        new_client: Callable[[], ModelClient],
        send: Send,
    ) -> None:
        self._settings = settings
        self._models = models
        self._new_client = new_client
        self._send_now = send
        self._starts: asyncio.Queue[str] = asyncio.Queue()  # the content of each interview
        self._live: _LiveInterview | None = None
        self._gone = False  # the page: begin nothing more

    async def _send(self, message: ServerMessage) -> None:
        if not self._gone:
            await self._send_now(message)

    async def run(self) -> None:
        while True:
            await self._send(State(state="idle"))
            content = await self._starts.get()
            if self._gone:
                return
            await self._send(State(state="busy"))
            try:
                interview, sources = await asyncio.to_thread(self._prepare, content)
            except (TreeError, ContentError, ConfigError, InterviewError) as error:
                log_event(logging.ERROR, "interview.start_failed", error=type(error).__name__)
                await self._send(Error(message=str(error)))
                continue
            self._live = _LiveInterview(interview, sources, self._new_client(), self._send)
            if self._gone:
                self._live.stop("closed")
            try:
                await self._live.run()
            finally:
                self._live = None
            if self._gone:
                return

    def _prepare(self, content: str) -> tuple[Interview, dict[str, str]]:
        """Make the interview, with the settings as they are now."""
        now = load_config().settings
        names = [name for name, setting in SETTINGS.items() if not setting.at_start]
        settings = replace(self._settings, **{name: getattr(now, name) for name in names})
        questions = max(1, round(settings.interview_minutes / MINUTES_PER_QUESTION))
        interview = create_interview(settings, self._models, content, PROMPTS_VERSION, questions)
        return interview, claim_sources(settings.content_dir / content, interview.tree)

    async def take(self, message: Start | Text | Typing | Retry | Finish) -> None:
        """A message of the page, which can come at any time."""
        if isinstance(message, Start):
            if not self._live and self._starts.empty():
                self._starts.put_nowait(message.content)
        elif not self._live:  # it crossed with the end of the interview
            log_event(logging.INFO, "interview.message_too_late", type=message.type)
        elif isinstance(message, Finish):
            self._live.stop("user")
        elif isinstance(message, Retry):
            self._live.retry.set()
        elif isinstance(message, Typing):
            self._live.typing()
        elif not self._live.hear(message.text):  # it crossed with the end of the wait
            log_event(logging.WARNING, "interview.message_too_late", type=message.type)
            await self._send(Error(message="Your last answer came too late, so it is not used."))

    def close(self) -> None:
        """The page is gone."""
        self._gone = True
        self._starts.put_nowait("")  # wakes ``run``
        if self._live:
            self._live.stop("closed")


class _Stopped(Exception):
    """``stop`` was called."""


@dataclass(frozen=True)
class _Spoken:
    """A turn of Claude, and when it began and ended."""

    asked: Asked
    started: datetime
    ended: datetime

    @property
    def text(self) -> str:
        return self.asked.text


class _LiveInterview:
    def __init__(
        self, interview: Interview, sources: dict[str, str], client: ModelClient, send: Send
    ) -> None:
        self._interview = interview
        self._sources = sources
        self._client = client
        self._send = send
        self._interviewer: Interviewer | None = None  # None while there is no session
        self._session = AsyncExitStack()
        self._deadline = 0.0  # by the clock of the event loop

        self._task: asyncio.Task[object] | None = None
        self._reason: EndReason | None = None  # once it is stopped
        self._can_stop = False  # at once, see ``_stoppable``

        self.retry = asyncio.Event()  # the user wants to try again what failed
        self._said: asyncio.Queue[str | None] = asyncio.Queue()  # see ``Listener``
        self._listening = False
        self._typing_since: datetime | None = None
        self._listener = Listener(self._said, self._prompt, SILENCE_SECONDS)

    def typing(self) -> None:
        self._typing_since = self._typing_since or datetime.now(UTC)
        self._said.put_nowait(None)

    def hear(self, answer: str) -> bool:
        """Whether the interview waits for an answer, so that it takes this one."""
        if not self._listening:
            return False
        self._listening = False
        self._said.put_nowait(answer.strip())
        return True

    def stop(self, reason: EndReason) -> None:
        """End the interview: now, or once what is being saved or closed is done."""
        if self._reason:
            return
        self._reason = reason
        if self._can_stop and self._task:
            self._task.cancel()

    @contextmanager
    def _stoppable(self, can: bool) -> Iterator[None]:
        """Whether ``stop`` breaks off what is in the block. If not, it takes effect after it."""
        before, self._can_stop = self._can_stop, can
        try:
            if can and self._reason:
                raise _Stopped
            yield
        except asyncio.CancelledError:
            # The app can cancel the task too, when it stops. That must go on.
            if not (can and self._reason and self._task) or self._task.uncancel():
                raise
            raise _Stopped from None
        finally:
            self._can_stop = before
        if before and self._reason:
            raise _Stopped

    async def run(self) -> None:
        self._task = asyncio.current_task()
        info = self._interview.info
        start = time.perf_counter()
        log_event(
            logging.INFO,
            "interview.start",
            folder=self._interview.folder,
            minutes=info.minutes,
            target=info.target_accuracy,
            expected_questions=info.expected_questions,
        )
        reason: EndReason = "closed"  # unless it ends in another way
        try:
            reason = await self._ask_all()
        except _Stopped:
            reason = self._reason or reason
        finally:
            try:  # before the session is closed, which can take seconds
                await self._finish(reason, start)
            finally:
                await self._close_session()

    async def _ask_all(self) -> EndReason:
        info = self._interview.info
        policy = PolicyRun(
            POLICIES[info.policy],
            self._interview.tree,
            info.seed,
            info.expected_questions,
            ScoringSnapshot(**info.snapshot.model_dump()),
            info.target_accuracy,
        )
        move = policy.move
        assert move  # a tree without problems has claims to ask about
        await self._save(self._interview.add_move, move)
        spoken = await self._turn(partial(Interviewer.first_question, move=move))
        await self._said_by_claude(spoken)
        clock = asyncio.get_running_loop().time
        self._deadline = clock() + info.minutes * MINUTE
        exchanges: list[Exchange] = []  # about the current claim
        while True:
            answer = await self._answer(move.claim_id)
            exchanges.append(Exchange(move.claim_id, spoken.text, answer, spoken.asked.step))
            # Whoever was asked a question can answer it, also when the time is up meanwhile.
            time_is_up = clock() >= self._deadline
            moves = policy.next_moves()
            if time_is_up:
                moves = dict.fromkeys(moves)  # Claude says goodbye
            ask = partial(
                Interviewer.next_question, exchanges=exchanges, moves=moves, steps=not time_is_up
            )
            spoken = await self._turn(ask)
            if spoken.asked.grade:  # else the question is about the same claim
                policy.answer(spoken.asked.grade)
                exchanges = []
                move = policy.move
                if move is None or time_is_up:
                    await self._said_by_claude(spoken)
                    return "time" if move else "target"
                await self._save(self._interview.add_move, move)
            await self._said_by_claude(spoken)

    async def _turn(self, ask: Callable[[Interviewer], AsyncGenerator[str | Asked]]) -> _Spoken:
        async def stream() -> _Spoken:
            await self._send(State(state="busy"))
            started = None
            with self._stoppable(True):
                if self._interviewer is None:
                    opening = self._client.open_session(
                        ROLE, system_prompt(self._interview.info.language)
                    )
                    session = await self._session.enter_async_context(opening)
                    self._interviewer = Interviewer(session, self._interview.tree, self._sources)
                async with aclosing(ask(self._interviewer)) as turn:
                    async for item in turn:
                        if isinstance(item, str):
                            started = started or datetime.now(UTC)
                            await self._send(Text(text=item))
                        else:
                            asked = item
            ended = datetime.now(UTC)
            return _Spoken(asked, started or ended, ended)

        return await self._until_it_works(stream)

    async def _said_by_claude(self, spoken: _Spoken) -> None:
        kind = spoken.asked.step
        await self._save_turn("interviewer", spoken.text, spoken.started, spoken.ended, kind)
        await self._send(End())

    async def _prompt(self, text: str) -> None:
        """What the app itself says after a silence."""
        now = datetime.now(UTC)
        await self._save_turn("interviewer", text, now, now, "Silence prompt")
        await self._send(Text(text=text))
        await self._send(End())

    async def _answer(self, claim_id: str) -> str:
        """What the person answers, empty after a silence."""
        self._typing_since = None
        self._listening = True
        left = max(0, round(self._deadline - asyncio.get_running_loop().time()))
        await self._send(State(state="listening", seconds_left=left))
        with self._stoppable(True):
            answer = await self._listener.answer(claim_id)
        self._listening = False
        while not self._said.empty():  # it came just when the silence ended
            answer = answer or self._said.get_nowait() or ""
        if answer:
            now = datetime.now(UTC)
            await self._save_turn("user", answer, self._typing_since or now, now)
        return answer

    async def _save_turn(
        self,
        speaker: Literal["interviewer", "user"],
        text: str,
        started: datetime,
        ended: datetime,
        kind: Kind | None = None,
    ) -> None:
        turn = await self._save(
            partial(self._interview.add_turn, speaker, text, started, ended, kind=kind)
        )
        log_event(
            logging.INFO,
            "interview.turn",
            number=turn.number,
            speaker=speaker,
            kind=kind,
            claim=self._interview.moves[-1].claim_id,
            seconds=round((ended - started).total_seconds(), 3),
        )

    async def _save[**Args, Saved](
        self, save: Callable[Args, Saved], *args: Args.args, **kwargs: Args.kwargs
    ) -> Saved:
        """Never broken off: else a line could still be written after the end of the interview."""

        async def in_thread() -> Saved:
            with self._stoppable(False):
                return await asyncio.to_thread(save, *args, **kwargs)

        return await self._until_it_works(in_thread)

    async def _until_it_works[Result](self, work: Callable[[], Awaitable[Result]]) -> Result:
        """Try it, and each time that it fails, again when the user says so. The clock waits."""
        clock = asyncio.get_running_loop().time
        while True:
            try:
                return await work()
            except (ModelError, CapReached, ConfigError, InterviewError) as error:
                failed = clock()
                log_event(logging.ERROR, "interview.paused", error=type(error).__name__)
                if not isinstance(error, InterviewError):
                    await self._close_session()  # it may not be able to go on
                self.retry.clear()
                await self._send(Error(message=str(error)))
                await self._send(State(state="failed"))
                with self._stoppable(True):
                    await self.retry.wait()
                self._deadline += clock() - failed

    async def _close_session(self) -> None:
        self._interviewer = None
        with self._stoppable(False):
            await self._session.aclose()

    async def _finish(self, reason: EndReason, start: float) -> None:
        problem = None
        left_open = self._interview.left_open
        try:
            await asyncio.to_thread(self._interview.finish, reason)
        except InterviewError as error:
            problem = str(error)
        log_event(
            logging.ERROR if problem else logging.INFO,
            "interview.end",
            reason=reason,
            left_open=left_open,
            questions=len(self._interview.moves),
            seconds=round(time.perf_counter() - start, 3),
        )
        if reason == "closed":
            return
        if problem:
            await self._send(Error(message=f"How the interview ended is not saved: {problem}"))
        folder = self._interview.folder
        await self._send(
            Note(message=f"The interview is over. {_WHY[reason]} It is saved in {folder}")
        )
