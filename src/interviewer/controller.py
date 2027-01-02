"""The interview in the chat of the page (FLOW-8): the loop and the clock.

The policy chooses what to ask about, Claude asks and grades, and all that is said is saved before
the interview goes on.
"""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterator, Sequence
from contextlib import AsyncExitStack, aclosing, contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

from interviewer.accuracy import ScoringSnapshot, accuracy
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
from interviewer.draft import MAX_DRAFTS, Draft, interrupt
from interviewer.ingest import ContentError
from interviewer.interview_store import (
    EndReason,
    Interview,
    InterviewError,
    Kind,
    LiveScores,
    Speaker,
    Turn,
    create_interview,
)
from interviewer.logs import log_event
from interviewer.model import ModelClient, ModelError, ModelSession
from interviewer.model_config import ModelConfig
from interviewer.policy import POLICIES, Move, PolicyRun
from interviewer.protocol import (
    Answer,
    End,
    Error,
    Finish,
    Note,
    Playing,
    Prepare,
    Retry,
    ServerMessage,
    Start,
    State,
    Text,
    Typing,
)
from interviewer.score import Grade, reported_mastery, topic_scores
from interviewer.speech import key_terms
from interviewer.tree import TopicTree, TreeError
from interviewer.usage import CapReached

MINUTE = 60.0  # seconds
# 25 questions in 30 minutes: the low end of FLOW-8, because follow ups take time too.
MINUTES_PER_QUESTION = 1.2
# To finish the last answer once the time is up, however slowly the user types.
GRACE_SECONDS = 120
# Without a word after the user broke into what Claude was writing, until Claude goes on. Well above
# the 5 seconds after which the page says again that the user is speaking or typing.
BARGE_IN_SECONDS = 10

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
        grade: Callable[[Path], None],
        send: Send,
    ) -> None:
        """``grade`` starts the grading of an interview that is over, in this folder."""
        self._settings = settings
        self._models = models
        self._new_client = new_client
        self._grade = grade
        self._send_now = send
        self._starts: asyncio.Queue[str] = asyncio.Queue()  # the content of each interview
        self._live: LiveInterview | None = None
        self._idle = False  # a new interview can start
        self._finish_wanted = False  # already while the interview is prepared
        self._gone = False  # the page: begin nothing more

    async def _send(self, message: ServerMessage) -> None:
        if not self._gone:
            await self._send_now(message)

    async def run(self) -> None:
        while True:
            self._idle = True
            self._finish_wanted = False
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
            self._live = LiveInterview(
                interview, sources, self._new_client(), self._grade, self._send
            )
            if self._gone:
                self._live.stop("closed")
            elif self._finish_wanted:
                self._live.stop("user")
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

    async def take(
        self, message: Start | Answer | Prepare | Typing | Playing | Retry | Finish
    ) -> None:
        """A message of the page, which can come at any time."""
        if isinstance(message, Start):
            if self._idle:  # until the last interview is over, not only until this one began
                self._idle = False
                self._starts.put_nowait(message.content)
        elif isinstance(message, Finish) and not self._live and not self._idle:
            self._finish_wanted = True
        elif not self._live:  # it crossed with the end of the interview
            log_event(logging.INFO, "interview.message_too_late", type=message.type)
        elif isinstance(message, Finish):
            self._live.stop("user")
        elif isinstance(message, Retry):
            self._live.retry.set()
        elif isinstance(message, Prepare):
            self._live.prepare(message.text, message.question)
        elif isinstance(message, Typing):
            self._live.typing(message.question)
        elif isinstance(message, Playing):
            self._live.playing(message.question)
        elif not self._live.hear(message.text, message.question):
            # It crossed with the end of the wait.
            log_event(logging.WARNING, "interview.message_too_late", type=message.type)
            await self._send(Error(message="Your last answer came too late, so it is not used."))

    def key_terms(self) -> str:
        """The words of the content that Whisper should expect. Empty without an interview."""
        return key_terms(self._live.tree) if self._live else ""

    def barge_in(self, spoken: int) -> bool:
        """The user broke in after so many characters. Whether that stops Claude."""
        return bool(self._live and self._live.barge_in(spoken))

    def repeat(self, question: int, *, aloud: bool) -> str:
        """What to say once more when the user asks for it, if there is something."""
        return self._live.repeat(question, aloud=aloud) if self._live else ""

    def heard_all(self) -> None:
        """The voice has said all to its end."""
        if self._live:
            self._live.heard_all()

    def wait(self, question: int) -> None:
        """The user wants time, until they answer this question or the interview is over."""
        if self._live:
            self._live.wait(question)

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
    # If the user broke in before the text was complete: how many characters were spoken. Then it is
    # no question, whatever it says.
    cut_at: int | None = None

    @property
    def text(self) -> str:
        return self.asked.text


class LiveInterview:
    """One interview, from its first question to its saved end. Its messages go to ``send``."""

    def __init__(
        self,
        interview: Interview,
        sources: dict[str, str],
        client: ModelClient,
        grade: Callable[[Path], None],
        send: Send,
    ) -> None:
        self._interview = interview
        self._sources = sources
        self._client = client
        self._grade = grade
        self._send = send
        self._open: tuple[ModelSession, Interviewer] | None = None
        self._session = AsyncExitStack()
        self._deadline = 0.0  # by the clock of the event loop
        self._snapshot = ScoringSnapshot(**interview.info.snapshot.model_dump())
        self._grades: dict[str, Grade] = {}  # provisional, by claim
        self._live: LiveScores | None = None  # after the last of them

        self._task: asyncio.Task[object] | None = None
        self._reason: EndReason | None = None  # once it is stopped
        self._can_stop = False  # at once, see ``_stoppable``

        self.retry = asyncio.Event()  # the user wants to try again what failed
        self._said: asyncio.Queue[str | None] = asyncio.Queue()  # see ``Listener``
        self._question = 0  # the number of the last question's turn
        self._question_text = ""  # empty if the user broke into it before it was complete
        self._listening: int | None = None  # for the answer to this question
        self._expired = False  # while listening: the time is up, with the grace period
        self._paused = False  # the clock: something failed
        self._typing_since: datetime | None = None
        # How many characters were spoken of a turn when the user broke in, by its number.
        self._cuts: dict[int, int] = {}
        self._saved_cuts: dict[int, int | None] = {}  # as the transcript has them
        self._voiced: int | None = None  # the turn that is spoken, None while Claude writes it
        # How many characters of it were spoken before it is repeated. None: all.
        self._voiced_before: int | None = 0
        self._cut_at: int | None = None  # the same for the one that Claude writes
        self._writing: ModelSession | None = None  # while the user can stop it
        self._stopping: asyncio.Task[None] | None = None  # which is then on its way to Claude
        self._unsaved: InterviewError | None = None  # why something said could not be saved
        self._listener = Listener(self._said, self._prompt, SILENCE_SECONDS)
        # To prepare the reply to an answer: what gives the exchanges with it, and the next moves.
        self._ahead: tuple[Callable[[str], list[Exchange]], dict[Grade, Move | None]] | None = None
        self._draft: Draft | None = None  # the last one for this question

    @property
    def tree(self) -> TopicTree:
        return self._interview.tree

    def typing(self, question: int) -> None:
        if question == self._listening:
            self._typing_since = self._typing_since or datetime.now(UTC)
            self._said.put_nowait(None)

    def playing(self, question: int) -> None:
        """The voice still speaks, so the silence of the user has not begun."""
        if question == self._listening:
            self._said.put_nowait(None)

    def hear(self, answer: str, question: int) -> bool:
        """Whether the interview waits for an answer to this question, so that it takes it."""
        if question != self._listening:
            return False
        self._listening = None
        self._said.put_nowait(answer.strip())
        return True

    def prepare(self, answer: str, question: int) -> None:
        """Let Claude reply to this already. It counts only if it becomes the answer."""
        if question != self._listening or not self._ahead or not self._open or self._reason:
            return
        with_answer, moves = self._ahead
        exchanges = with_answer(answer.strip())
        before = self._draft
        if before and (before.exchanges == exchanges or before.number >= MAX_DRAFTS):
            return
        if self._now() < self._deadline:  # else no other question comes
            session, interviewer = self._open
            turn = interviewer.next_question(exchanges, moves)
            self._draft = Draft(session, interviewer, exchanges, turn, before)

    def repeat(self, question: int, *, aloud: bool) -> str:
        """See ``Controller``. ``aloud``: it will be spoken, and not only looked up."""
        if question != self._listening:
            return ""
        if not self._question_text:  # so there is nothing to repeat: Claude goes on
            self.hear("", question)
            return ""
        self._said.put_nowait(None)  # the time to think begins anew
        if aloud:
            self._voiced = question
            self._voiced_before = self._cuts.get(question)
        return self._question_text

    def heard_all(self) -> None:
        """Only now, because a repetition can fail or be stopped too."""
        if self._voiced:
            self._cuts.pop(self._voiced, None)

    def wait(self, question: int) -> None:
        if question == self._listening:
            self._listener.wait()

    def barge_in(self, spoken: int) -> bool:
        """See ``Controller``. What is complete counts as asked, because the page shows it."""
        if self._voiced:
            if self._voiced_before is not None:
                self._cuts[self._voiced] = max(spoken, self._voiced_before)
            return False
        if self._cut_at is None:
            self._cut_at = spoken
            if self._writing:
                self._stopping = asyncio.create_task(
                    interrupt(self._writing, "bargein.claude_goes_on")
                )
        return bool(self._writing)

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
            self._snapshot,
            info.target_accuracy,
        )
        move = policy.move
        assert move  # a tree without problems has claims to ask about
        await self._save(self._interview.add_move, move)
        spoken = await self._turn(partial(Interviewer.first_question, move=move))
        assert spoken  # it has no time limit
        await self._said_by_claude(spoken)
        self._deadline = self._now() + info.minutes * MINUTE
        exchanges: list[Exchange] = []  # about the current claim
        while True:
            moves = policy.next_moves()
            with_answer = partial(self._with_answer, exchanges, move.claim_id, spoken)
            self._ahead = with_answer, moves
            answer = await self._answer(move.claim_id)
            self._ahead = None
            if answer is None:
                return "time"
            exchanges = with_answer(answer)
            next_question = partial(Interviewer.next_question, exchanges=exchanges)
            # Whoever was asked a question in time can answer it, but no other comes after that.
            following = None
            while self._now() < self._deadline:
                ask = partial(next_question, moves=moves)
                following = await self._turn(ask, in_time=True, exchanges=exchanges)
                if following is None or following.cut_at is None:
                    break
                exchanges[-1] = await self._hear_out(exchanges[-1], following)
                following = None
            time_is_up = following is None
            if following is None:
                goodbye = partial(next_question, moves=dict.fromkeys(moves), steps=False)
                following = await self._turn(goodbye)
                assert following
            spoken = following
            if spoken.asked.grade:  # else the question is about the same claim
                policy.answer(spoken.asked.grade)
                self._update_live(move.claim_id, spoken.asked.grade)
                exchanges = []
                move = policy.move
                if move is None or time_is_up:
                    await self._said_by_claude(spoken)
                    return "time" if move else "target"
                await self._save(self._interview.add_move, move, self._live)
            await self._said_by_claude(spoken)

    def _with_answer(
        self, before: list[Exchange], claim_id: str, spoken: _Spoken, answer: str
    ) -> list[Exchange]:
        """All exchanges about the claim, with this answer to the current question."""
        cut = self._cuts.get(self._question)
        heard = None if cut is None else spoken.text[:cut]
        return [*before, Exchange(claim_id, spoken.text, answer, spoken.asked.step, heard)]

    async def _hear_out(self, last: Exchange, response: _Spoken) -> Exchange:
        """The user broke into the response to this answer: what they say now belongs to it."""
        text, cut = response.text, response.cut_at
        turn = await self._save_broken_off(text, response.started, response.ended, cut)
        self._question, self._question_text = turn.number, ""
        await self._send(State(state="busy"))  # so the page knows that the text stays as it is
        more = await self._answer(last.claim_id, BARGE_IN_SECONDS)
        answer = "\n".join(filter(None, [last.answer, more]))
        return replace(last, answer=answer, response_heard=text[:cut])

    def _update_live(self, claim_id: str, grade: Grade) -> None:
        """The scores with this answer, from the same estimates that the policy goes by."""
        start = time.perf_counter()
        self._grades[claim_id] = grade
        scores = topic_scores(self._interview.tree, self._grades)
        self._live = LiveScores(
            claim_id=claim_id,
            grade=grade,
            mastery=reported_mastery(scores),
            accuracy=accuracy(scores, self._snapshot).reported(),
        )
        log_event(
            logging.INFO,
            "live.update",
            answers=len(self._grades),
            mastery=self._live.mastery,
            accuracy=self._live.accuracy,
            seconds=round(time.perf_counter() - start, 3),
        )

    def _now(self) -> float:
        return asyncio.get_running_loop().time()

    async def _turn(
        self,
        ask: Callable[[Interviewer], AsyncGenerator[str | Asked]],
        *,
        in_time: bool = False,
        exchanges: Sequence[Exchange] = (),
    ) -> _Spoken | None:
        """What Claude says. If it fails, it is asked again when the user says so.

        ``in_time``: say nothing and return None if the time is up before the first word. Only then
        can the user stop it: else there is no answer that they can add to, or no time for that.
        ``exchanges``: what Claude replies to, if that can have been prepared.
        """
        self._voiced = None
        while True:
            await self._send(State(state="busy"))
            text = ""
            started = datetime.now(UTC)
            late = False
            self._cut_at = self._stopping = None
            try:
                with self._stoppable(True):
                    draft = await self._prepared(exchanges)
                    session, interviewer = await self._open_session()
                    self._writing = session if in_time else None
                    reply = draft.stream() if draft else ask(interviewer)
                    async with aclosing(reply) as turn:
                        async for item in turn:
                            if isinstance(item, Asked):
                                asked = item
                            elif in_time and not text and self._now() >= self._deadline:
                                if not late:
                                    await session.interrupt()  # and read it to its end
                                late = True
                            elif self._writing and self._cut_at is not None:
                                pass  # it was on its way when the user broke in
                            else:
                                started = started if text else datetime.now(UTC)
                                text += item
                                await self._send(Text(text=item))
                    if self._stopping:  # else it could stop the next turn
                        await self._stopping
                    self._draft = None
                if late:
                    return None
                ended = datetime.now(UTC)
                if self._writing and self._cut_at is not None:
                    return _Spoken(replace(asked, text=text), started, ended, self._cut_at)
                return _Spoken(asked, started, ended)
            except (ModelError, CapReached, ConfigError) as error:
                await self._save_interrupted(text, started)
                await self._close_session()  # it may not be able to go on
                await self._wait_for_retry(error)
            except Exception:  # stopped, or the page is gone
                await self._save_interrupted(text, started)
                raise
            finally:
                self._writing = None

    async def _prepared(self, exchanges: Sequence[Exchange]) -> Draft | None:
        """The draft for just these exchanges. Any other is stopped, and never shown."""
        draft = self._draft
        if draft and draft.exchanges == exchanges and not draft.failed:
            return draft  # kept, so that it ends with the session if this turn does not end well
        if draft:
            await draft.drop("other answer" if exchanges else "time is up")
            if draft.broken:
                await self._close_session()
            self._draft = None
        return None

    async def _open_session(self) -> tuple[ModelSession, Interviewer]:
        if self._open is None:
            opening = self._client.open_session(ROLE, system_prompt(self._interview.info.language))
            session = await self._session.enter_async_context(opening)
            self._open = session, Interviewer(session, self._interview.tree, self._sources)
        return self._open

    async def _save_interrupted(self, text: str, started: datetime) -> None:
        """The page has shown this, so it was said, but it is no question that was asked."""
        if text:
            await self._save_broken_off(text, started, datetime.now(UTC), self._cut_at)

    async def _save_broken_off(
        self, text: str, started: datetime, ended: datetime, spoken: int | None
    ) -> Turn:
        """``text``: what the page showed of it. ``spoken``: how much of that was, if known."""
        turn = await self._save_turn("interviewer", text, started, ended, interrupted_at=len(text))
        if spoken is not None:
            self._cuts[turn.number] = spoken
        return turn

    async def _said_by_claude(self, spoken: _Spoken) -> None:
        turn = await self._save_turn(
            "interviewer", spoken.text, spoken.started, spoken.ended, spoken.asked.step
        )
        self._question = self._voiced = turn.number
        self._question_text, self._voiced_before = spoken.text, 0
        if self._cut_at is not None:
            self._cuts[turn.number] = self._cut_at
        await self._send(End())

    async def _prompt(self, text: str) -> None:
        """What the app itself says after a silence."""
        now = datetime.now(UTC)
        turn = await self._save_turn("interviewer", text, now, now, "Silence prompt")
        self._voiced, self._voiced_before = turn.number, 0
        await self._send(Text(text=text))
        await self._send(End())

    async def _answer(self, claim_id: str, patience: float | None = None) -> str | None:
        """What the person answers, empty after a silence, None if the time ran out.

        ``patience``: as in ``Listener``, and such a silence is not saved either.
        """
        self._typing_since = None
        self._expired = False
        self._listening = self._question
        self._check_limit(self._question)
        await self._send(
            State(
                state="listening",
                question=self._question,
                seconds_left=round(self._deadline - self._now()),
                grace_seconds=GRACE_SECONDS,
            )
        )
        answer = ""
        stopped = False
        try:
            with self._stoppable(True):
                answer = await self._listener.answer(claim_id, patience)
        except _Stopped:
            stopped = True
        self._listening = None
        while not self._said.empty():  # it came just when the wait ended
            item = self._said.get_nowait()
            answer = answer or item or ""
        if answer:  # also when it is stopped: it was sent before
            now = datetime.now(UTC)
            await self._save_turn("user", answer, self._typing_since or now, now)
        if stopped:
            raise _Stopped
        if not answer:
            if self._expired:
                return None
            if patience:
                return ""
            # At once, because the next turn of Claude can fail: the claim is not left open.
            now = datetime.now(UTC)
            await self._save_turn("app", "", now, now, "No answer")
        return answer

    def _check_limit(self, question: int) -> None:
        """End the wait for an answer when the time is up, also if the user is still typing.

        By an empty answer, not a cancel, which could break off a save.
        """
        if self._listening != question:
            return
        left = self._deadline + GRACE_SECONDS - self._now()
        if left <= 0 and not self._paused:
            self._expired = True
            self._listening = None
            self._said.put_nowait("")
        else:
            asyncio.get_running_loop().call_later(
                min(max(left, 0.1), 1), self._check_limit, question
            )

    async def _save_turn(
        self,
        speaker: Speaker,
        text: str,
        started: datetime,
        ended: datetime,
        kind: Kind | None = None,
        interrupted_at: int | None = None,
    ) -> Turn:
        previous = self._interview.turns[-1].number if self._interview.turns else 0
        cut = self._cuts.get(previous)
        add = partial(self._interview.add_turn, speaker, text, started, ended)
        add = partial(add, interrupted_at, kind, cut)
        # The question can be repeated after the silence prompt, which has saved its cut already.
        question, heard = self._question, self._cuts.get(self._question)
        if question != previous and self._saved_cuts.get(question, heard) != heard:
            add = partial(add, question, heard)
            self._saved_cuts[question] = heard
        turn = await self._save(add)
        self._saved_cuts[previous] = cut
        log_event(
            logging.INFO,
            "interview.turn",
            number=turn.number,
            speaker=speaker,
            kind=kind,
            interrupted=interrupted_at is not None,
            claim=self._interview.moves[-1].claim_id,
            seconds=round((ended - started).total_seconds(), 3),
        )
        return turn

    async def _save[**Args, Saved](
        self, save: Callable[Args, Saved], *args: Args.args, **kwargs: Args.kwargs
    ) -> Saved:
        """Never broken off: else a line could still be written after the end of the interview.

        If it fails, it is tried again when the user says so, and once more when they end it.
        """
        while True:
            try:
                with self._stoppable(False):
                    return await asyncio.to_thread(save, *args, **kwargs)
            except InterviewError as error:
                if self._reason:
                    self._unsaved = error
                    raise _Stopped from error
                try:
                    await self._wait_for_retry(error)
                except _Stopped:
                    pass

    async def _wait_for_retry(self, error: Exception) -> None:
        """Until the user wants to try again. The clock waits too."""
        failed = self._now()
        log_event(logging.ERROR, "interview.paused", error=type(error).__name__)
        self.retry.clear()
        self._paused = True
        try:
            await self._send(Error(message=str(error)))
            await self._send(State(state="failed"))
            with self._stoppable(True):
                await self.retry.wait()
        finally:
            self._deadline += self._now() - failed
            self._paused = False

    async def _close_session(self) -> None:
        self._open = None
        draft, self._draft = self._draft, None
        with self._stoppable(False):
            if draft:
                await draft.close()
            await self._session.aclose()

    async def _finish(self, reason: EndReason, start: float) -> None:
        problem = None
        try:
            await asyncio.to_thread(self._interview.finish, reason, self._live, bool(self._unsaved))
        except InterviewError as error:
            problem = error
        end = self._interview.end
        log_event(
            logging.ERROR if problem or self._unsaved else logging.INFO,
            "interview.end",
            reason=reason,
            left_open=end and end.left_open,
            saved=not problem,
            questions=len(self._interview.moves),
            seconds=round(time.perf_counter() - start, 3),
        )
        folder = self._interview.folder
        if not problem and not self._unsaved:  # else the user must first say that they want it
            self._grade(folder)  # before the page is told, which then asks how far that is
        if reason == "closed":
            return
        if self._unsaved:
            await self._send(Error(message=f"The last thing said is not saved: {self._unsaved}"))
        if problem:
            message = f"The interview stopped, but its end is not saved: {problem}"
            await self._send(Error(message=f"{message}\nWhat was saved before is in {folder}"))
            return
        message = f"The interview is over. {_WHY[reason]} It is saved in {folder}"
        if self._unsaved:
            message += (
                "\nIt is not graded by itself, because the last thing said is missing. You can "
                "have it graded as it is on the page Results."
            )
            await self._send(Note(message=message))
            return
        await self._send(Note(message=message, interview=folder.name))
