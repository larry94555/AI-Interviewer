"""Speech to text on this computer: text while the person speaks, and the final text at the end.

``load_speech`` loads Whisper once, for as long as the app runs. Each answer is a
``Transcription``: ``feed`` takes the sound as it arrives, ``finish`` gives the whole text.
"""

import asyncio
import logging
import re
import time
import wave
from collections import Counter
from collections.abc import Callable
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
LONGEST = 15.0
QUIET = 0.2  # seconds: the sound is cut in the middle of the quietest stretch of this length
LIMIT = 3.0  # seconds that ``finish`` waits for each LONGEST of sound that is left
MAX_TERMS_CHARS = 600  # Whisper reads at most 223 tokens, and drops the first ones of more

# 16-bit sound of one channel at SAMPLE_RATE, and the key terms, to text.
Hear = Callable[[bytes, str], str]


class SpeechError(Exception):
    """Speech cannot be turned into text. The message is written for the user."""


@dataclass(frozen=True)
class Heard:
    text: str
    # False: Whisper took too long, so the text is the last partial one and its end can be missing.
    complete: bool


def load_speech() -> Hear:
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

    def hear(sound: bytes, terms: str) -> str:
        samples = numpy.frombuffer(sound, dtype="<i2").astype("float32") / 32768
        try:
            segments, _ = model.transcribe(
                samples,
                language="en",
                initial_prompt=terms or None,
                beam_size=1,
                condition_on_previous_text=False,
                without_timestamps=True,
                # What bounds the work: one more try instead of five when the text looks wrong,
                # and no more tokens than the fastest speech has. Otherwise Whisper can repeat
                # itself for seconds.
                temperature=(0.0, 0.4),
                best_of=1,
                max_new_tokens=10 + 8 * len(sound) // SECOND,
            )
            return " ".join(segment.text.strip() for segment in segments)
        except Exception as error:
            log_event(logging.ERROR, "stt.error", error=type(error).__name__)
            raise SpeechError(f"Whisper cannot turn the sound into text: {error}") from error

    hear(bytes(SECOND), "")
    seconds = round(time.perf_counter() - start, 3)
    log_event(logging.INFO, "stt.load", model=MODEL, download=download, seconds=seconds)
    return hear


class Transcription:
    """One spoken answer. ``show`` gets the whole text so far, each time that it changed."""

    def __init__(self, hear: Hear, terms: str, show: Callable[[str], None]) -> None:
        self._hear = hear
        self._terms = terms
        self._show = show
        self._done: list[str] = []  # the texts of the parts that were cut off
        self._sound = bytearray()  # since the last cut
        self._heard = 0  # bytes of ``_sound`` that are in ``_text``
        self._text = ""  # the last partial one
        self._seconds = 0.0  # of sound in the whole answer
        self._work: asyncio.Task[None] | None = None
        self._failed = False

    def feed(self, sound: bytes) -> None:
        """Take the next sound: whole 16-bit samples of one channel at SAMPLE_RATE."""
        if len(sound) % 2:
            raise ValueError("the sound ends in the middle of a sample")
        self._sound += sound
        self._seconds += len(sound) / SECOND
        if (self._work is None or self._work.done()) and self._due() and not self._failed:
            self._work = asyncio.create_task(self._follow())

    async def finish(self) -> Heard:
        """The text of the whole answer. Call it once, after the last ``feed``."""
        start = time.perf_counter()
        parts = 1 + len(self._sound) // int(LONGEST * SECOND)
        complete = True
        try:
            async with asyncio.timeout(LIMIT * parts):
                if self._work:
                    await self._work
                if self._heard < len(self._sound):
                    await self._catch_up()
        except TimeoutError:  # Whisper cannot be stopped, but its work is bounded: see ``hear``
            complete = False
        log_event(
            logging.INFO if complete else logging.WARNING,
            "stt.final",
            seconds=round(time.perf_counter() - start, 3),
            audio_seconds=round(self._seconds, 1),
            complete=complete,
        )
        return Heard(self._text, complete)

    def _due(self) -> bool:
        return len(self._sound) - self._heard >= STEP * SECOND

    async def _follow(self) -> None:
        """Make the text again while there is enough new sound."""
        try:
            while self._due():
                start = time.perf_counter()
                await self._catch_up()
                seconds = round(time.perf_counter() - start, 3)
                audio = round(self._seconds, 1)
                log_event(logging.INFO, "stt.partial", seconds=seconds, audio_seconds=audio)
        except SpeechError:  # logged already; ``finish`` tries again and then tells
            self._failed = True

    async def _catch_up(self) -> None:
        """The text of all the sound there is now."""
        while len(self._sound) > LONGEST * SECOND:
            cut = quiet_place(bytes(self._sound[: int(LONGEST * SECOND)]))
            text = await asyncio.to_thread(self._hear, bytes(self._sound[:cut]), self._terms)
            self._done.append(text)
            del self._sound[:cut]
            self._heard = 0
        sound = bytes(self._sound)
        last = await asyncio.to_thread(self._hear, sound, self._terms)
        self._heard = len(sound)
        text = " ".join(filter(None, [*self._done, last]))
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


async def play(sound: bytes, transcription: Transcription, chunk: float = 0.1) -> Heard:
    """Feed a recording as fast as it was spoken, as a microphone would."""
    size = int(chunk * SAMPLE_RATE) * 2
    start = time.perf_counter()
    for at in range(0, len(sound), size):
        piece = sound[at : at + size]
        # By the clock, so that the waits do not add up to more than the recording.
        await asyncio.sleep(start + (at + len(piece)) / SECOND - time.perf_counter())
        transcription.feed(piece)
    return await transcription.finish()
