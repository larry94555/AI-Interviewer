"""The microphone of the page: what is said becomes text that the user can correct and send.

The sound comes in all the time while the microphone is on, also while Claude speaks. Each spoken
answer is a ``SpokenTurn``, and a ``Transcription`` makes the text of it. Nothing here answers a
question: the page shows the text, and what the user sends is an ordinary ``Answer``.

Whatever fails here, also in the libraries of the models, only switches the microphone off: the
interview goes on by typing.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import partial

from interviewer.config import ConfigError, load_config
from interviewer.controls import spoken_control
from interviewer.jobs import Once
from interviewer.logs import log_event
from interviewer.protocol import (
    Audio,
    EndTurn,
    Error,
    Heard,
    Hold,
    Microphone,
    ServerMessage,
    Speech,
)
from interviewer.speech import (
    SAMPLE_RATE,
    Recognizer,
    SpeechError,
    Transcription,
    load_speech,
)
from interviewer.turns import SpeechChance, SpokenTurn, load_vad

Loaded = tuple[Recognizer, Callable[[], SpeechChance]]


def log_barge_in(by: str, speech: float = 0.0) -> None:
    """``speech``: seconds that the user had been speaking when it was noticed."""
    log_event(logging.INFO, "bargein.detected", by=by, speech=speech)


class SpeechModels(Once[Loaded]):
    """Whisper and Silero VAD, for when the microphone is first used."""

    def __init__(self) -> None:
        super().__init__(lambda: (load_speech(), load_vad()))


@dataclass
class _Spoken:
    number: int
    turn: SpokenTurn
    transcription: Transcription
    text: str = ""  # the last partial one
    told: bool = False  # the page knows that it began
    paused: bool = False  # the user may be done
    cut: bool = False  # by a failure, so the user was not done


class Listening:
    """The microphone of one page. ``take`` gets its messages, and ``run`` does the slow work."""

    def __init__(
        self,
        models: SpeechModels,
        terms: Callable[[], str],
        send: Callable[[ServerMessage], Awaitable[None]],
    ) -> None:
        """``terms``: the key terms for Whisper, as they are when an answer begins."""
        self._models = models
        self._terms = terms
        self._send = send
        # What takes long, one after the other, so that the texts come in the order of the answers.
        self._work: asyncio.Queue[Callable[[], Awaitable[None]]] = asyncio.Queue()
        # For the page. It hears of a new answer also while the text of the last one is made.
        self._out: asyncio.Queue[ServerMessage] = asyncio.Queue()
        self._wanted = False  # by the user; it is on once ``_spoken`` is there
        self._loaded: Loaded | None = None
        self._pause = 0.0
        self._held = False
        self._over_voice = False  # the interviewer's voice plays
        self._barged: float | None = None  # when speech began over it, until that is asked for
        self._spoken: _Spoken | None = None  # the answer that is heard, or that can begin
        self._count = 0
        self._since = 0.0

    async def run(self) -> None:
        """Until it is cancelled, or ``send`` raises because the page is gone."""
        both = [asyncio.create_task(self._work_all()), asyncio.create_task(self._send_all())]
        try:
            await asyncio.gather(*both)
        finally:
            for task in both:
                task.cancel()

    async def _work_all(self) -> None:
        while True:
            work = await self._work.get()
            await work()

    async def _send_all(self) -> None:
        while True:
            await self._send(await self._out.get())

    def take(self, message: Microphone | Audio | Hold | EndTurn | Speech) -> None:
        try:
            self._take(message)
        except Exception as error:  # such as of Silero VAD
            spoken, self._spoken = self._spoken, None
            if spoken and spoken.told:  # what was said until now is not lost
                spoken.cut = True
                spoken.transcription.feed(spoken.turn.end())
                self._work.put_nowait(partial(self._finish, spoken))
            self._fail(error)

    def _take(self, message: Microphone | Audio | Hold | EndTurn | Speech) -> None:
        if isinstance(message, Microphone):
            if message.on and not self._wanted:
                self._work.put_nowait(self._switch_on)
            elif not message.on and self._spoken:
                self._switch_off()
            self._wanted = message.on
        elif isinstance(message, Hold):
            self._held = message.on
            if self._spoken:
                self._spoken.turn.hold(message.on)
        elif isinstance(message, Speech):
            self._over_voice = message.on
            if message.on:  # not when it ends, because that is what a barge in does
                self._barged = None
            if self._spoken:
                self._spoken.turn.over_voice(message.on)
        elif not self._spoken:
            pass  # it crossed with the end of the microphone
        elif isinstance(message, EndTurn):
            self._spoken.transcription.feed(self._spoken.turn.end())
            self._hear(b"")
        elif message.rate != SAMPLE_RATE:
            log_event(logging.ERROR, "mic.wrong_rate", rate=message.rate)
            self._switch_off()
            self._wanted = False
            self._refuse(f"its sound must have {SAMPLE_RATE} Hz")
        else:
            self._hear(message.pcm)

    def since_barge_in(self) -> float | None:
        """Seconds since speech was noticed over the voice. Asked for once. None: it was not."""
        barged, self._barged = self._barged, None
        return None if barged is None else time.perf_counter() - barged

    async def _switch_on(self) -> None:
        start = time.perf_counter()
        try:
            self._loaded = await self._models.get()
            # Each time, so that the user can change it and go on with the same interview.
            self._pause = (await asyncio.to_thread(load_config)).settings.turn_pause_ms / 1000
            if not self._wanted or self._spoken:  # switched off meanwhile, or off and on
                return
            self._spoken = self._next()
        except Exception as error:
            self._fail(error)
            return
        self._since = time.perf_counter()
        seconds = round(self._since - start, 3)
        log_event(logging.INFO, "mic.on", pause=self._pause, seconds=seconds)
        self._out.put_nowait(Microphone(on=True))

    def _fail(self, error: Exception) -> None:
        self._wanted = False
        # The detail only for what has no message for the user. It never has what was said.
        known = isinstance(error, SpeechError | ConfigError)
        detail = {} if known else {"detail": str(error)}
        log_event(logging.ERROR, "mic.failed", error=type(error).__name__, **detail)
        self._refuse(str(error) if known else "the speech models failed. The log says more")

    def _refuse(self, why: str) -> None:
        self._out.put_nowait(Error(message=f"The microphone is off: {why}"))
        self._out.put_nowait(Microphone(on=False))

    def _switch_off(self) -> None:
        """What was said until now is still turned into text."""
        assert self._spoken
        self._spoken.transcription.feed(self._spoken.turn.end())
        self._hear(b"")
        self._spoken = None
        log_event(logging.INFO, "mic.off", seconds=round(time.perf_counter() - self._since, 1))

    def _next(self) -> _Spoken:
        assert self._loaded
        recognizer, fresh_vad = self._loaded
        self._count += 1
        turn = SpokenTurn(fresh_vad(), self._pause)
        turn.hold(self._held)
        turn.over_voice(self._over_voice)

        def show(text: str) -> None:
            spoken.text = text
            self._tell(spoken)

        spoken = _Spoken(self._count, turn, Transcription(recognizer, self._terms(), show))
        return spoken

    def _hear(self, sound: bytes) -> None:
        while True:
            spoken = self._spoken
            assert spoken
            spoken.transcription.feed(spoken.turn.feed(sound))
            if spoken.turn.began and not spoken.told:
                spoken.told = True
                if self._over_voice:
                    self._barged = time.perf_counter()
                    log_barge_in("speech", spoken.turn.noticed_after)
                self._tell(spoken)  # the page stops the voice
            if spoken.turn.paused and not spoken.paused:
                spoken.transcription.pause(partial(self._tell_pause, spoken))
            spoken.paused = spoken.turn.paused
            if not spoken.turn.over:
                return
            self._work.put_nowait(partial(self._finish, spoken))
            sound = spoken.turn.rest  # the next answer begins with it
            self._spoken = None  # in case that the next one fails
            self._spoken = self._next()

    def _tell(self, spoken: _Spoken) -> None:
        self._out.put_nowait(Heard(turn=spoken.number, text=spoken.text))

    def _tell_pause(self, spoken: _Spoken, text: str) -> None:
        if text and spoken_control(text) not in ("wait", "repeat"):  # these are no answers
            self._out.put_nowait(Heard(turn=spoken.number, text=text, paused=True))

    async def _finish(self, spoken: _Spoken) -> None:
        try:
            heard = await spoken.transcription.finish()
            text, complete = heard.text, heard.complete and not spoken.cut
        except Exception as error:
            known = isinstance(error, SpeechError)
            if not known:  # else it is logged already
                log_event(logging.ERROR, "mic.text_failed", error=type(error).__name__)
            why = str(error) if known else "What you said could not be turned into text."
            self._out.put_nowait(Error(message=why))
            text, complete = spoken.text, False
        control = spoken_control(text) if complete else None
        last = Heard(turn=spoken.number, text=text, final=True, complete=complete, control=control)
        self._out.put_nowait(last)
