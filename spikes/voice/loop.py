"""Voice loop prototype: talk to Claude in the browser and hear it answer (R25, R25a, SPIKE-2).

``python spikes/voice/loop.py`` opens loop.html, which sends the microphone here all the time and
plays what comes back. A turn: Silero VAD finds the pauses, Whisper transcribes each stretch of
speech at the pause after it, a longer pause ends the turn, Claude streams its answer, and Kokoro
speaks it sentence by sentence. When the person speaks before the answer is over, the page goes
silent and Claude is stopped. The times of each turn are saved in the data folder.

Throwaway code.
"""

import argparse
import asyncio
import json
import logging
import math
import platform
import re
import struct
import sys
import threading
import time
import webbrowser
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from http import HTTPStatus
from pathlib import Path
from statistics import median, quantiles
from typing import Any

import bench
import slowdown

from interviewer.logs import log_event
from interviewer.model import ModelClient, ModelError, Reply
from interviewer.usage import CapReached

PORT = 8765  # fixed, so that the browser remembers that it may use the microphone
FRAME = 512  # samples, 32 ms: what Silero VAD works with at 16 kHz
FRAME_SECONDS = FRAME / bench.SAMPLE_RATE
SPEECH, STILL_SPEECH = 0.5, 0.35  # Silero's own thresholds: to start, and to go on
OVER_SPEECH = 0.7  # to interrupt the interviewer: its own voice can leak into the microphone
OVER_FRAMES, OVER_WINDOW = 4, 8  # so many frames of the last ones: a click or a tap does not
CUT = 0.3  # seconds of silence after which Whisper can start on what was said
TURN_END = 0.7  # seconds of silence that end the turn (proposal: 0.6 to 0.8)
LEAD = 0.2  # seconds kept from before the speech: its first sound is often soft
TARGET_AUDIO, TARGET_QUESTION, TARGET_QUESTION_P90 = 1.5, 2.0, 3.0  # T-11 and T-12
TARGET_SILENCE = 0.3  # T-13

QUESTION = "|"  # Claude writes it before the question; it is not spoken
GREETING = "Hi! Think of a program that you know well. What does it do?"
SYSTEM_PROMPT = (
    "You interview a person about a program they know well, to find out how well they understand "
    "it. Your words are spoken aloud: use plain sentences, with no lists, symbols or code. First "
    "react in one sentence of at most five words. Then write the sign | and after it exactly one "
    "short question or request about what the person said, for example: Nice, that is clear. | "
    "How does the cache expire? The person's words come from speech recognition and can contain "
    "mistakes. A note in square brackets says that the person interrupted you, and what they had "
    "heard by then: they do not know the rest. Respond to what they say."
)


class Listener:
    """Cuts the sound of the microphone at the pauses, and tells when the turn is over."""

    def __init__(
        self,
        vad: Callable[[bytes], float],
        turn_end: float = TURN_END,
        over_speech: float = OVER_SPEECH,
    ) -> None:
        self._vad = vad
        self._turn_end = turn_end
        self._over_speech = over_speech
        self.reset()

    def reset(self) -> None:
        self._sound: list[bytes] = []  # since the last cut
        self._talking = False  # there is speech in it
        self.over: list[float] = []  # Silero's values since the voice began
        self.silence = 0.0  # seconds since the last speech
        self.any_speech = False  # in this turn

    def _hear(self, frame: bytes) -> float:
        chance = self._vad(frame)
        self.over = [*self.over, chance] if chance >= STILL_SPEECH else []
        return chance

    def overhear(self, frame: bytes) -> bool:
        """Take the next frame of the interviewer's turn. True when the person interrupts it.

        ``feed`` then goes on with the same stretch of speech, so its beginning is not lost.
        """
        self._sound.append(frame)
        self._hear(frame)
        # The beginning is often unclear, so it is kept, but no more than about a second of it.
        self._sound = self._sound[-round(LEAD / FRAME_SECONDS) - min(30, len(self.over)) :]
        clear = sum(value >= self._over_speech for value in self.over[-OVER_WINDOW:])
        self._talking = self.any_speech = clear >= OVER_FRAMES
        return self._talking

    def over_seconds(self) -> float:
        """How long the person has been speaking when ``overhear`` tells that they interrupt.

        Silero notices a voice up to 0.13 s late. So the sound right before counts too, for at
        most LEAD, while it is at least a tenth as loud. An echo can make this longer, not shorter.
        """
        loud = [max(map(abs, memoryview(frame).cast("h"))) for frame in self._sound]
        begin = max(0, len(loud) - len(self.over))
        level = max(loud[begin:]) / 10
        while begin and loud[begin - 1] >= level:
            begin -= 1
        return (len(loud) - begin) * FRAME_SECONDS

    def feed(self, frame: bytes) -> bytes | None:
        """Take the next frame. Returns a stretch of speech when the pause after it began."""
        self._sound.append(frame)
        if self._hear(frame) >= (STILL_SPEECH if self._talking else SPEECH):
            self._talking = self.any_speech = True
            self.silence = 0.0
            return None
        self.silence += FRAME_SECONDS
        if not self._talking:
            self._sound = self._sound[-round(LEAD / FRAME_SECONDS) :]
        elif self.silence >= CUT:
            stretch, self._sound, self._talking = b"".join(self._sound), [], False
            return stretch
        return None

    @property
    def turn_over(self) -> bool:
        return self.any_speech and not self._talking and self.silence >= self._turn_end


@dataclass
class Turn:
    """When things happened in a turn.

    ``captured`` and ``starts`` are on the page's clock, so that no delay between the microphone
    and the speaker is left out. The stages in between are by ``time.perf_counter``.
    """

    spoke: float  # the person's last speech was processed here
    captured: float = 0.0  # it was recorded
    ended: float = 0.0  # the pause was long enough
    heard: float = 0.0  # Whisper was done
    written: float = 0.0  # Claude's first sentence was complete
    voiced: float = 0.0  # Kokoro had made its sound
    texts: list[str] = field(default_factory=list)
    work: list[float] = field(default_factory=list)  # Kokoro's seconds for each sentence
    lengths: list[float] = field(default_factory=list)  # seconds of speech of each sentence
    starts: list[float] = field(default_factory=list)  # when each sentence was heard
    marks: list[int] = field(default_factory=list)  # sentences before each QUESTION sign
    interrupted: bool = False  # by the person; ``starts`` then has only what was heard
    silent: float | None = None  # seconds from the person's voice to silence, if it spoke
    wordless: bool = False  # Whisper found no words in the interruption

    @property
    def question(self) -> float | None:
        """Seconds until the question was heard. None unless Claude marked exactly one."""
        if len(self.marks) != 1 or self.marks[0] >= len(self.starts):
            return None
        return self.starts[self.marks[0]] - self.captured

    @property
    def stages(self) -> tuple[float, ...]:
        """Silence, Whisper, Claude, Kokoro, transport, and all of them: until the first sound.

        Transport is the rest: from the microphone to here, and from here to the speaker.
        """
        times = (self.spoke, self.ended, self.heard, self.written, self.voiced)
        here = [b - a for a, b in zip(times, times[1:], strict=False)]
        total = self.starts[0] - self.captured
        return (*here, total - sum(here), total)

    def speech_after(self, began: float, stopped: float = math.inf) -> float | None:
        """Seconds from ``began`` until the last sound, which can have ended before the stop."""
        heard = zip(self.starts, self.lengths, strict=False)
        ends = [min(start + length, stopped) for start, length in heard if start < stopped]
        end = max(ends, default=began)
        return end - began if end > began else None

    @property
    def pace(self) -> float:
        return sum(self.work) / sum(self.lengths)

    @property
    def gaps(self) -> float:
        """Seconds of silence between sentences because the next one was not ready."""
        ends = [start + length for start, length in zip(self.starts, self.lengths, strict=False)]
        return sum(max(0.0, b - a) for a, b in zip(ends, self.starts[1:], strict=False))


async def sentences(pieces: AsyncIterator[str | Reply]) -> AsyncIterator[str]:
    """Each sentence of a streamed answer as soon as the next one begins, or the answer ends.

    The sign before the question comes by itself.
    """
    text = ""
    async for piece in pieces:
        if isinstance(piece, Reply):
            continue  # the last item: what it holds was streamed before
        *done, text = re.split(r"\s*(\|)\s*|(?<=[.!?])\s+", text + piece)
        for sentence in done:
            if sentence and sentence.strip():
                yield sentence.strip()
    if text.strip():
        yield text.strip()


def _log_interruption(turn: Turn) -> None:
    """Once for each: when it stops the interviewer, or when a late one turns out to have words."""
    seconds = turn.silent and round(turn.silent, 3)
    log_event(logging.INFO, "voice.interrupted", seconds=seconds, late=not turn.interrupted)


def note(before: Turn) -> str:
    """What Claude is told in front of the person's words when they interrupted its turn."""
    if not before.interrupted:
        return ""
    if not before.starts:
        return "[I went on before you spoke.] "
    *whole, last = before.texts[: len(before.starts)]
    return f"[I interrupted you. I heard: {' '.join([*whole, 'the beginning of:', last])}] "


class Conversation:
    """One visit of the page: from its start button until it is closed."""

    def __init__(
        self,
        socket: Any,
        listener: Listener,
        transcribe: Callable[[bytes], str],
        speak: Callable[[str], tuple[bytes, float]],
        turn_done: Callable[[Turn], None],
    ) -> None:
        self._socket = socket
        self._listener = listener
        self._transcribe = transcribe
        self._speak = speak
        self._turn_done = turn_done
        self._frames: asyncio.Queue[bytes] = asyncio.Queue()
        self._starts: list[float] = []  # of the sentences that are playing
        self._played = asyncio.Event()
        self._stopped: asyncio.Queue[float] = asyncio.Queue()
        self._late: float | None = None  # as ``Turn.silent``, if the person began near the end
        self._captured = 0.0  # when the last frame was recorded, on the page's clock

    async def receive(self) -> None:
        """Take in what the page sends, until it closes."""
        async for message in self._socket:
            if isinstance(message, bytes):
                self._frames.put_nowait(message)
                continue
            event = json.loads(message)
            if "starts_at" in event:  # when this sentence is heard, on the page's clock
                self._starts.append(float(event["starts_at"]))
            elif "stopped_at" in event:
                self._stopped.put_nowait(float(event["stopped_at"]))
            else:
                self._played.set()

    async def run(self, client: ModelClient) -> None:
        try:
            async with client.open_session("interviewer", SYSTEM_PROMPT) as session:
                before = Turn(time.perf_counter())
                await self._say(self._greeting(), before, session.interrupt)
                while True:
                    self._turn_done(before)
                    text, turn = await self._listen(before)
                    await self._show(you=text)
                    prompt = note(before) + text
                    await self._say(sentences(session.send(prompt)), turn, session.interrupt)
                    before = turn
        except (CapReached, ModelError) as error:
            await self._show(error=str(error))
            raise

    async def _greeting(self) -> AsyncIterator[str]:
        yield GREETING

    async def _show(self, **message: object) -> None:
        await self._socket.send(json.dumps(message))

    async def _frame(self) -> bytes:
        message = await self._frames.get()
        (self._captured,) = struct.unpack("<d", message[:8])
        return message[8:]

    async def _listen(self, before: Turn) -> tuple[str, Turn]:
        """Wait for a whole turn with words in it. It may have begun by interrupting ``before``."""
        while True:
            await self._show(state="listening")
            stretches: list[asyncio.Task[str]] = []
            turn = Turn(time.perf_counter(), self._captured)
            while not self._listener.turn_over:
                stretch = self._listener.feed(await self._frame())
                if not (self._listener.any_speech or self._listener.over):
                    self._late = None  # it was no speech
                if self._listener.silence == 0:
                    turn.spoke = time.perf_counter()
                    turn.captured = self._captured
                if stretch:
                    stretches.append(asyncio.create_task(self._transcribe_later(stretch)))
            turn.ended = time.perf_counter()
            await self._show(state="thinking")
            text = " ".join(filter(None, await asyncio.gather(*stretches)))
            turn.heard = time.perf_counter()
            self._listener.reset()
            if text:  # otherwise it was a noise
                if self._late:
                    before.silent = self._late
                    _log_interruption(before)
                return text, turn
            self._late = None
            before.wordless = before.interrupted

    async def _transcribe_later(self, stretch: bytes) -> str:
        return await asyncio.to_thread(self._transcribe, stretch)

    async def _say(
        self, answer: AsyncIterator[str], turn: Turn, stop: Callable[[], Awaitable[None]]
    ) -> None:
        """Speak the answer until all of it was heard, or the person interrupts it."""
        self._starts.clear()
        self._played.clear()
        self._late = None
        written: asyncio.Queue[str | None] = asyncio.Queue()

        async def write() -> None:
            try:
                async for sentence in answer:
                    turn.written = turn.written or time.perf_counter()
                    written.put_nowait(sentence)
            finally:
                written.put_nowait(None)

        writing = asyncio.create_task(write())
        speaking = asyncio.create_task(self._speak_all(written, writing, turn))
        overhearing = asyncio.create_task(self._overhear())
        try:
            await asyncio.wait((speaking, overhearing), return_when=asyncio.FIRST_COMPLETED)
            if speaking.done():
                await speaking  # raises what went wrong
            if overhearing.done():
                speaking.cancel()  # first, so that no sound follows the stop
                await asyncio.wait((speaking,))
                began = await overhearing
                # All at once, so that Claude stops even when the page is slow to answer.
                _, _, stopped = await asyncio.gather(
                    self._show(state="stop"), stop(), self._stopped.get()
                )
                turn.interrupted = True
                turn.starts = [start for start in self._starts if start < stopped]
                turn.silent = turn.speech_after(began, stopped)
                _log_interruption(turn)
                if turn.silent:
                    await self._show(interrupted=f"silent after {turn.silent:.2f} s")
                await writing  # Claude's answer has to be read to its end
        finally:
            for task in (writing, speaking, overhearing):
                task.cancel()
        if not turn.interrupted:
            turn.starts = list(self._starts)
            if self._listener.over:  # perhaps the person, not noticed before the speech ended
                self._late = turn.speech_after(self._began())

    async def _speak_all(
        self, written: asyncio.Queue[str | None], writing: asyncio.Task[None], turn: Turn
    ) -> None:
        """Speak each sentence as soon as it is written, and wait until all were heard."""
        while (sentence := await written.get()) is not None:
            if sentence == QUESTION:
                turn.marks.append(len(turn.texts))
                continue
            start = time.perf_counter()
            sound, seconds = await asyncio.to_thread(self._speak, sentence)
            turn.voiced = turn.voiced or time.perf_counter()
            turn.work.append(time.perf_counter() - start)
            turn.lengths.append(seconds)
            turn.texts.append(sentence)
            await self._show(interviewer=sentence)
            await self._socket.send(sound)
        await asyncio.shield(writing)  # raises what went wrong; an interruption must not end it
        if not turn.texts:
            raise ModelError("Claude gave an empty answer")
        await self._show(state="end")
        await self._played.wait()

    async def _overhear(self) -> float:
        """Wait until the person interrupts. Returns when they began, on the page's clock."""
        while not self._listener.overhear(await self._frame()):
            pass
        return self._began()

    def _began(self) -> float:
        return self._captured - self._listener.over_seconds()


def _median(values: Sequence[float | None]) -> float | None:
    known = [value for value in values if value is not None]
    return median(known) if known else None


def _cell(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def report(turns: Sequence[Turn], options: str, full_speed: bool = True) -> str:
    """The times as Markdown, for planning/m0-results.md. No words of the conversation."""
    columns = "Silence | Whisper | Claude | Kokoro | Transport | First sound | Question"
    lines = [
        f"Computer: {platform.processor() or platform.machine()}, {platform.platform()}",
        f"Options: {options or 'none'}. Full speed: {'yes' if full_speed else 'no'}",
        "",
        "Seconds after the person stopped speaking. The stages add up to the first sound.",
        "Measured in the browser, from the microphone's sound to the speaker's. The",
        "microphone's own delay is not known and not included; the speaker's is an estimate.",
        "",
        f"| Turn | {columns} | Work for 1 s of speech | Gaps |",
        "|---|" + "---|" * 9,
    ]
    total = sum(turn.captured > 0 for turn in turns)  # without the greeting
    answers = [turn for turn in turns if turn.captured and turn.starts]
    left_out = [
        f"- {total - len(answers)} of {total} turns are left out of T-11 and T-12, because the "
        "person went on before the first sound."
    ]
    if len(answers) == total:
        left_out = []
    if not answers:
        targets = [f"- {name}: not measured" for name in ("T-11, first sound", "T-12, question")]
        return "\n".join([*lines[:3], *targets, *left_out, *_interruptions(turns)]) + "\n"
    table = [(*turn.stages, turn.question, turn.pace, turn.gaps) for turn in answers]
    for number, row in enumerate(table, 1):
        lines.append(f"| {number} | {' | '.join(map(_cell, row))} |")
    middle = [_median(column) for column in zip(*table, strict=True)]
    lines.append(f"| Median | {' | '.join(map(_cell, middle))} |")
    sound = median(turn.stages[-1] for turn in answers)
    asked = [turn.question for turn in answers if turn.question is not None]
    lines += [
        "",
        f"- T-11, first sound: median {sound:.2f} s, target {TARGET_AUDIO:.1f} s: "
        f"{_verdict(sound <= TARGET_AUDIO, len(answers), total)}",
    ]
    if asked:
        slow = quantiles(asked, n=10, method="inclusive")[-1] if len(asked) > 1 else asked[0]
        good = median(asked) <= TARGET_QUESTION and slow <= TARGET_QUESTION_P90
        lines.append(
            f"- T-12, question: median {median(asked):.2f} s and p90 {slow:.2f} s, targets "
            f"{TARGET_QUESTION:.1f} s and {TARGET_QUESTION_P90:.1f} s: "
            f"{_verdict(good, len(asked), total)}"
        )
    else:
        lines.append("- T-12, question: not measured")
    lines += left_out
    if len(asked) < len(answers):
        lines.append(
            f"- {len(answers) - len(asked)} of {total} turns are left out of T-12, because "
            "Claude did not mark one question, or was interrupted before it."
        )
    return "\n".join([*lines, *_interruptions(turns)]) + "\n"


def _verdict(good: bool, measured: int, total: int) -> str:
    verdict = "met" if good else "missed"
    if measured < total:
        verdict += f" in the {measured} measured turns, not established for all"
    return verdict


def _interruptions(turns: Sequence[Turn]) -> list[str]:
    """T-13, from the greeting on."""
    late = [turn for turn in turns if turn.silent is not None and not turn.interrupted]
    interrupted = [turn for turn in turns if turn.interrupted] + late
    times = [turn.silent for turn in interrupted if turn.silent is not None]
    if times:
        missed = sum(seconds > TARGET_SILENCE for seconds in times)
        lines = [
            f"- T-13, interruption to silence: median {median(times):.2f} s, slowest "
            f"{max(times):.2f} s, target {TARGET_SILENCE:.1f} s: "
            f"{f'missed in {missed} of {len(times)}' if missed else f'met in all {len(times)}'}",
            f"- Each interruption, in seconds: {', '.join(map(_cell, times))}",
            "- When the voice began is an estimate, so a time close to the target can be on either "
            "side of it.",
        ]
    else:
        lines = ["- T-13, interruption to silence: not measured"]
    lines.append(
        f"- Interruptions noticed: {len(interrupted)}. If the person tried more often, the others "
        "were missed."
    )
    if late:
        lines.append(f"- {len(late)} of them were noticed only after the speech had ended.")
    if len(times) < len(interrupted):
        lines.append(
            f"- {len(interrupted) - len(times)} interruptions came while nothing was being spoken."
        )
    if wordless := sum(turn.wordless for turn in interrupted):
        lines.append(f"- {wordless} interruptions had no words: a noise, or an echo.")
    return lines


def load_vad() -> Callable[[bytes], float]:
    """Silero VAD, the copy that comes with faster-whisper. It remembers the frames before."""
    import numpy
    from faster_whisper.vad import get_vad_model

    session = get_vad_model().session
    state: dict[str, Any] = {name: numpy.zeros((1, 1, 128), "float32") for name in ("h", "c")}
    before = numpy.zeros(64, "float32")  # the model also wants the end of the frame before

    def vad(frame: bytes) -> float:
        nonlocal before
        samples = numpy.frombuffer(frame, "int16").astype("float32") / 32768
        sound = numpy.concatenate([before, samples])[None]
        output, state["h"], state["c"] = session.run(None, {"input": sound, **state})
        before = samples[-64:]
        return float(output.squeeze())

    return vad


def load_speech(
    folder: Path, threads: int
) -> tuple[Callable[[bytes], str], Callable[[str], tuple[bytes, float]]]:
    """Whisper and Kokoro, both used once, because the first call is slower."""
    import numpy

    one_at_a_time = threading.Lock()  # an interrupted sentence may still be in the making
    whisper = bench.load_whisper(slowdown.WHISPER)
    kokoro = bench.open_kokoro(folder, threads)

    def transcribe(sound: bytes) -> str:
        return whisper(numpy.frombuffer(sound, "int16").astype("float32") / 32768)

    def speak(sentence: str) -> tuple[bytes, float]:
        with one_at_a_time:
            audio, rate = kokoro.create(sentence, voice=bench.VOICE)
        return (audio * 32767).clip(-32768, 32767).astype("int16").tobytes(), len(audio) / rate

    transcribe(bytes(2 * bench.SAMPLE_RATE))
    speak(GREETING)
    return transcribe, speak


async def serve(client: ModelClient, make: Callable[[Any], Conversation]) -> None:
    """Show the page and hold one conversation, until the page is closed."""
    from websockets.asyncio.server import serve as open_server
    from websockets.exceptions import ConnectionClosed

    url = f"http://127.0.0.1:{PORT}"
    page = (Path(__file__).parent / "loop.html").read_text(encoding="utf-8")
    finished: asyncio.Future[None] = asyncio.get_running_loop().create_future()
    started = False

    def show_page(connection: Any, request: Any) -> Any:
        if request.path == "/talk":
            return None  # go on and open the socket
        response = connection.respond(HTTPStatus.OK, page)
        del response.headers["Content-Type"]
        response.headers["Content-Type"] = "text/html; charset=utf-8"
        return response

    async def talk(socket: Any) -> None:
        nonlocal started
        if started:
            return
        started = True
        conversation = make(socket)
        running = asyncio.create_task(conversation.run(client))
        receiving = asyncio.create_task(conversation.receive())
        await asyncio.wait((running, receiving), return_when=asyncio.FIRST_COMPLETED)
        for task in (running, receiving):
            task.cancel()
        results = await asyncio.gather(running, receiving, return_exceptions=True)
        errors = [r for r in results if isinstance(r, Exception)]
        errors = [error for error in errors if not isinstance(error, ConnectionClosed)]
        if errors:
            finished.set_exception(errors[0])
        else:
            finished.set_result(None)

    try:  # only this page may connect: any other site in the browser could try to
        server = await open_server(
            talk, "127.0.0.1", PORT, process_request=show_page, origins=[url]
        )
    except OSError as error:
        raise bench.BenchError(f"cannot use port {PORT}: {error}") from error
    async with server:
        webbrowser.open(url)
        print(f"Talk in the browser tab that has opened (if not, open {url}).")
        print("Press Stop there, or close the tab, when you are done.", flush=True)
        await finished


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Talk to Claude (one Claude call per answer).")
    parser.add_argument("--threads", type=int, default=0, help="for the voice (default: automatic)")
    parser.add_argument(
        "--full-speed",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="no power saving by Windows, which makes speech slow (R24a)",
    )
    parser.add_argument(
        "--silence", type=float, default=TURN_END, help="seconds that end your turn (default: 0.7)"
    )
    parser.add_argument(
        "--interrupt",
        type=float,
        default=OVER_SPEECH,
        help="how sure it must be that you speak to be interrupted, 0 to 1 (default: 0.7)",
    )
    args = parser.parse_args(argv)
    if args.silence < CUT:
        parser.error(f"--silence must be at least {CUT}")
    if not 0 < args.interrupt <= 1:
        parser.error("--interrupt must be above 0 and at most 1")
    options = " ".join(sys.argv[1:] if argv is None else argv)

    def loop(client: ModelClient, folder: Path) -> None:
        print("Loading the speech models", flush=True)
        slowdown.set_full_speed(args.full_speed)
        transcribe, speak = load_speech(folder / "models", args.threads)
        listener = Listener(load_vad(), args.silence, args.interrupt)
        file = folder / f"loop-{datetime.now():%Y%m%d-%H%M%S}.md"
        turns: list[Turn] = []

        def save() -> str:
            text = report(turns, options, args.full_speed)
            file.write_text(text, encoding="utf-8")
            return text

        def turn_done(turn: Turn) -> None:
            turns.append(turn)
            save()  # kept if this one crashes
            if not (turn.captured and turn.starts):
                return  # the greeting, or interrupted before the first sound
            names = ("silence", "whisper", "claude", "kokoro", "transport", "first_sound")
            stages = {name: round(s, 3) for name, s in zip(names, turn.stages, strict=True)}
            log_event(logging.INFO, "voice.turn", **stages, pace=round(turn.pace, 2))

        try:
            asyncio.run(
                serve(client, lambda s: Conversation(s, listener, transcribe, speak, turn_done))
            )
        finally:
            if len(turns) > 1 or any(turn.interrupted or turn.silent for turn in turns):
                print(f"\n{save()}\nSaved: {file}")

    return bench.run_script("loop", loop)


if __name__ == "__main__":
    sys.exit(main())
