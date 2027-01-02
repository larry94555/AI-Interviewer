"""Speech to text on this computer: text while the person speaks, and the final text at the end.

``load_speech`` loads Whisper once, for as long as the app runs, as a ``Recognizer``. Each answer
is a ``Transcription``: ``feed`` takes the sound as it arrives, ``finish`` gives the whole text.

The wait for a text has a time limit, but the work does not: Whisper runs in a thread, and nothing
can stop it there. ``Recognizer`` says what happens to work that nobody waits for any more.
"""

import asyncio
import logging
import re
import threading
import time
import wave
from collections import Counter
from collections.abc import AsyncIterator, Callable
from concurrent.futures import Future
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

import numpy

from interviewer.full_speed import set_full_speed
from interviewer.logs import log_event
from interviewer.tree import TopicTree

MODEL = "base.en"  # chosen in R24: as accurate on Larry's voice as small.en, and faster
SAMPLE_RATE = 16_000  # what Whisper works with
SECOND = 2 * SAMPLE_RATE  # bytes: 16-bit samples, one channel

STEP = 1.0  # seconds of new sound before the text is made again
# Seconds of sound that are heard at once. What is longer is cut, and the text of the first part
# then stays: so the work for a long answer does not grow with it.
LONGEST = 12.0
QUIET = 0.2  # seconds: the sound is cut in the middle of the quietest stretch of this length
# Seconds that ``finish`` waits for each LONGEST of sound that is left. It limits the wait, not the
# work of Whisper, which goes on: see ``Recognizer``.
LIMIT = 3.0
# Tokens that a text may have for each second of sound, and 10 more: about twice as many as speech
# has. A text with as many counts as cut short.
TOKENS = 8
MAX_TERMS_CHARS = 600  # Whisper reads at most 223 tokens, and drops the first ones of more


class SpeechError(Exception):
    """Speech cannot be turned into text. The message is written for the user."""


@dataclass(frozen=True)
class Heard:
    text: str
    # False: some of it can be missing. Whisper reached its limit of tokens, or it took too long and
    # this is the last partial text.
    complete: bool


# 16-bit sound of one channel at SAMPLE_RATE, and the key terms, to text.
Hear = Callable[[bytes, str], Heard]


class Recognizer:
    """Whisper, which works on one stretch of sound at a time.

    When the wait for a text is given up, Whisper finishes that work all the same, and its text is
    thrown away. Until then nothing else is started, because two at once would slow each other
    down. An answer that has to wait for this logs ``stt.waiting``, and the wait counts for the
    time limit of its ``finish``. The app only stops once the work is done.
    """

    def __init__(self, hear: Hear) -> None:
        self.hear = hear
        self._current: Future[Heard] | None = None  # the last work, done or not
        self._given_up = False  # nobody waits for it

    async def text(self, sound: bytes, terms: str) -> Heard:
        while self._current and not self._current.done():
            if self._given_up:
                log_event(logging.WARNING, "stt.waiting")
            with suppress(SpeechError):  # told to the one who asked for it
                await asyncio.wrap_future(self._current)
        work: Future[Heard] = Future()
        work.set_running_or_notify_cancel()  # from now on it cannot be cancelled
        self._current, self._given_up = work, False
        # Not a daemon: Python crashes if it stops while Whisper works. And not one of
        # ``asyncio.to_thread``, which ``asyncio.run`` waits for before the user is told anything.
        threading.Thread(target=self._work, args=(work, sound, terms)).start()
        try:
            return await asyncio.wrap_future(work)
        except asyncio.CancelledError:
            self._given_up = True
            log_event(logging.WARNING, "stt.given_up", audio_seconds=round(len(sound) / SECOND, 1))
            raise

    def _work(self, work: Future[Heard], sound: bytes, terms: str) -> None:
        start = time.perf_counter()
        heard, failure = Heard("", complete=False), None
        try:
            heard = self.hear(sound, terms)
        except Exception as error:
            failure = error
        if self._given_up:  # before it is done, because then the next work can begin
            seconds = round(time.perf_counter() - start, 3)
            log_event(logging.WARNING, "stt.late", seconds=seconds)
        if failure:
            work.set_exception(failure)
        else:
            work.set_result(heard)


def load_speech() -> Recognizer:
    """Load Whisper, and use it once so that the first answer is not slower than the others.

    The first time on a computer it is downloaded. Later it is loaded without the network.
    """
    from faster_whisper import WhisperModel  # takes a second, and most commands do not need it

    start = time.perf_counter()
    try:
        set_full_speed(True)
    except OSError as error:  # speech still works, only slower
        log_event(logging.WARNING, "stt.full_speed_refused", error=str(error))

    def load(downloaded: bool) -> WhisperModel:
        return WhisperModel(
            MODEL, device="cpu", compute_type="int8", local_files_only=not downloaded
        )

    download = False
    try:
        try:
            model = load(downloaded=False)
        except Exception:  # not there, or only a part of it
            download = True
            model = load(downloaded=True)
    except Exception as error:  # the download raises errors of several libraries
        log_event(logging.ERROR, "stt.load_error", model=MODEL, error=type(error).__name__)
        raise SpeechError(f"cannot download or load Whisper {MODEL}: {error}") from error

    def hear(sound: bytes, terms: str) -> Heard:
        most = 10 + TOKENS * len(sound) // SECOND
        samples = numpy.frombuffer(sound, dtype="<i2").astype("float32") / 32768
        try:
            segments, _ = model.transcribe(
                samples,
                language="en",
                initial_prompt=terms or None,
                beam_size=1,
                condition_on_previous_text=False,
                without_timestamps=True,
                # What keeps the work short, without a limit in seconds: one more try instead of
                # five when the text looks wrong, and no more tokens than the fastest speech has.
                # Otherwise Whisper can repeat itself for seconds.
                temperature=(0.0, 0.4),
                best_of=1,
                # Twice as many, because Whisper stops at half of this and the key terms together.
                # With all key terms and LONGEST it is just below the 448 that Whisper can take.
                max_new_tokens=2 * most,
            )
            made = list(segments)  # Whisper works while this is read
        except Exception as error:
            log_event(logging.ERROR, "stt.error", error=type(error).__name__)
            raise SpeechError(f"Whisper cannot turn the sound into text: {error}") from error
        # Then it was stopped, and there may have been more words.
        capped = any(len(segment.tokens) >= most for segment in made)
        if capped:
            seconds = round(len(sound) / SECOND, 1)
            log_event(logging.WARNING, "stt.capped", tokens=most, audio_seconds=seconds)
        return Heard(" ".join(segment.text.strip() for segment in made), complete=not capped)

    hear(bytes(SECOND), "")
    seconds = round(time.perf_counter() - start, 3)
    log_event(logging.INFO, "stt.load", model=MODEL, download=download, seconds=seconds)
    return Recognizer(hear)


class Transcription:
    """One spoken answer. ``show`` gets the whole text so far, each time that it changed."""

    def __init__(self, recognizer: Recognizer, terms: str, show: Callable[[str], None]) -> None:
        self._recognizer = recognizer
        self._terms = terms
        self._show = show
        self._done: list[Heard] = []  # the parts that were cut off
        self._sound = bytearray()  # since the last cut
        self._heard = 0  # bytes of ``_sound`` that are in ``_text``
        self._text = ""  # the last partial one
        self._complete = True  # as in ``Heard``, for ``_text``
        self._seconds = 0.0  # of sound in the whole answer
        self._work: asyncio.Task[None] | None = None
        self._failed = False
        self._paused: Callable[[str], None] | None = None  # see ``pause``

    def feed(self, sound: bytes) -> None:
        """Take the next sound: whole 16-bit samples of one channel at SAMPLE_RATE."""
        if len(sound) % 2:
            raise ValueError("the sound ends in the middle of a sample")
        self._sound += sound
        self._seconds += len(sound) / SECOND
        if sound:
            self._paused = None
        if self._due():
            self._go_on()

    def pause(self, tell: Callable[[str], None]) -> None:
        """The user is silent: make the text of all the sound now, and ``tell`` it.

        Not if more sound comes first, or if some of the text can be missing.
        """
        self._paused = tell
        self._go_on()

    def _go_on(self) -> None:
        if (self._work is None or self._work.done()) and not self._failed:
            self._work = asyncio.create_task(self._follow())

    async def finish(self) -> Heard:
        """The text of the whole answer. Call it once, after the last ``feed``."""
        start = time.perf_counter()
        parts = 1 + len(self._sound) // int(LONGEST * SECOND)
        in_time = True
        try:
            async with asyncio.timeout(LIMIT * parts):
                if self._work:
                    await self._work
                if self._heard < len(self._sound):
                    await self._catch_up()
        except TimeoutError:  # what Whisper still does is given up: see ``Recognizer``
            in_time = False
        complete = in_time and self._complete
        log_event(
            logging.INFO if complete else logging.WARNING,
            "stt.final",
            seconds=round(time.perf_counter() - start, 3),
            audio_seconds=round(self._seconds, 1),
            complete=complete,
        )
        return Heard(self._text, complete)

    def _due(self) -> bool:
        new = len(self._sound) - self._heard
        return new >= STEP * SECOND or (self._paused is not None and new > 0)

    async def _follow(self) -> None:
        """Make the text again while there is enough new sound."""
        try:
            while self._due():
                start = time.perf_counter()
                await self._catch_up()
                seconds = round(time.perf_counter() - start, 3)
                audio = round(self._seconds, 1)
                log_event(logging.INFO, "stt.partial", seconds=seconds, audio_seconds=audio)
            tell, self._paused = self._paused, None
            if tell and self._complete:
                tell(self._text)
        except SpeechError:  # logged already; ``finish`` tries again and then tells
            self._failed = True

    async def _catch_up(self) -> None:
        """The text of all the sound there is now."""
        while len(self._sound) > LONGEST * SECOND:
            cut = quiet_place(bytes(self._sound[: int(LONGEST * SECOND)]))
            part = await self._recognizer.text(bytes(self._sound[:cut]), self._terms)
            self._done.append(part)
            del self._sound[:cut]
            self._heard = 0
        sound = bytes(self._sound)
        last = await self._recognizer.text(sound, self._terms)
        self._heard = len(sound)
        parts = [*self._done, last]
        self._complete = all(part.complete for part in parts)
        text = " ".join(part.text for part in parts if part.text)
        if text != self._text:
            self._text = text
            self._show(text)


def quiet_place(sound: bytes) -> int:
    """Where to cut the sound: at its quietest place in the second half, most likely a pause."""
    samples = numpy.frombuffer(sound, dtype="<i2").astype("float64")
    width = int(QUIET * SAMPLE_RATE)
    first = len(samples) // 2
    energy = numpy.concatenate(([0.0], numpy.cumsum(samples[first:] ** 2)))
    quietest = int(numpy.argmin(energy[width:] - energy[:-width]))
    return 2 * (first + quietest + width // 2)


def key_terms(tree: TopicTree) -> str:
    """Words of the content that Whisper should expect: the topics, then names from the code."""
    topics = sorted(tree.walk(), key=lambda item: item[0])  # main topics first
    names = Counter(
        name
        for _, topic in topics
        for claim in topic.claims
        # Such as TopicTree, topicTree and topic_tree.
        for name in re.findall(r"\b\w*(?:[a-z][A-Z]|[^\W_]_[^\W_])\w*", claim.text)
    )
    terms = ""
    for term in dict.fromkeys(
        [*(topic.title for _, topic in topics), *(n for n, _ in names.most_common())]
    ):
        longer = f"{terms}, {term}" if terms else term
        if len(longer) > MAX_TERMS_CHARS:
            break
        terms = longer
    return terms


def read_recording(file: Path) -> bytes:
    """The sound of a WAV file, which must have the format that ``feed`` takes."""
    try:
        with wave.open(str(file), "rb") as recording:
            kind = (recording.getnchannels(), recording.getsampwidth(), recording.getframerate())
            sound = recording.readframes(recording.getnframes())
    except (OSError, EOFError, wave.Error) as error:
        raise SpeechError(f"cannot read {file} as a WAV recording: {error}") from error
    if kind != (1, 2, SAMPLE_RATE) or not sound:
        raise SpeechError(f"{file} must have 16-bit sound of one channel at {SAMPLE_RATE} Hz")
    return sound


async def as_spoken(sound: bytes, chunk: float = 0.1) -> AsyncIterator[bytes]:
    """A recording in pieces, as fast as it was spoken, as a microphone gives them."""
    size = int(chunk * SAMPLE_RATE) * 2
    start = time.perf_counter()
    for at in range(0, len(sound), size):
        piece = sound[at : at + size]
        # By the clock, so that the waits do not add up to more than the recording.
        await asyncio.sleep(start + (at + len(piece)) / SECOND - time.perf_counter())
        yield piece
