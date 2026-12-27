"""Voice loop prototype: talk to Claude in the browser and hear it answer (roadmap R25, SPIKE-2).

``python spikes/voice/loop.py`` opens loop.html, which sends the microphone here all the time and
plays what comes back. A turn: Silero VAD finds the pauses, Whisper transcribes each stretch of
speech at the pause after it, a longer pause ends the turn, Claude streams its answer, and Kokoro
speaks it sentence by sentence. The times of each turn are saved in the data folder.

Throwaway code. The interviewer cannot be interrupted yet: that is R25a.
"""

import argparse
import asyncio
import json
import logging
import platform
import re
import sys
import time
import webbrowser
from collections.abc import AsyncIterator, Callable, Sequence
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
CUT = 0.3  # seconds of silence after which Whisper can start on what was said
TURN_END = 0.7  # seconds of silence that end the turn (proposal: 0.6 to 0.8)
LEAD = 0.2  # seconds kept from before the speech: its first sound is often soft
TARGET_AUDIO, TARGET_QUESTION, TARGET_QUESTION_P90 = 1.5, 2.0, 3.0  # T-11 and T-12

GREETING = "Hi! Think of a program that you know well. What does it do?"
SYSTEM_PROMPT = (
    "You interview a person about a program they know well, to find out how well they understand "
    "it. Your words are spoken aloud: use plain sentences, with no lists, symbols or code. First "
    "react in one sentence of at most five words. Then ask exactly one short question about what "
    "the person said. The person's words come from speech recognition and can contain mistakes."
)


class Listener:
    """Cuts the sound of the microphone at the pauses, and tells when the turn is over."""

    def __init__(self, vad: Callable[[bytes], float], turn_end: float = TURN_END) -> None:
        self._vad = vad
        self._turn_end = turn_end
        self.reset()

    def reset(self) -> None:
        self._sound: list[bytes] = []  # since the last cut
        self._talking = False  # there is speech in it
        self.silence = 0.0  # seconds since the last speech
        self.any_speech = False  # in this turn

    def feed(self, frame: bytes) -> bytes | None:
        """Take the next frame. Returns a stretch of speech when the pause after it began."""
        self._sound.append(frame)
        if self._vad(frame) >= (STILL_SPEECH if self._talking else SPEECH):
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
    """When things happened in a turn, by ``time.perf_counter``."""

    spoke: float  # the person's last speech
    ended: float = 0.0  # the pause was long enough
    heard: float = 0.0  # Whisper was done
    written: float = 0.0  # Claude's first sentence was complete
    voiced: float = 0.0  # Kokoro had made its sound
    texts: list[str] = field(default_factory=list)
    work: list[float] = field(default_factory=list)  # Kokoro's seconds for each sentence
    lengths: list[float] = field(default_factory=list)  # seconds of speech of each sentence
    starts: list[float] = field(default_factory=list)  # when each sentence was heard

    @property
    def question(self) -> float:
        """Seconds until the question was heard: the first sentence with a question mark."""
        asked = [start for text, start in zip(self.texts, self.starts, strict=True) if "?" in text]
        return (asked or self.starts)[0] - self.spoke

    @property
    def stages(self) -> tuple[float, ...]:
        """Silence, Whisper, Claude, Kokoro, browser, and all of them: until the first sound."""
        times = (self.spoke, self.ended, self.heard, self.written, self.voiced, self.starts[0])
        return (*(b - a for a, b in zip(times, times[1:], strict=False)), times[-1] - times[0])

    @property
    def pace(self) -> float:
        return sum(self.work) / sum(self.lengths)

    @property
    def gaps(self) -> float:
        """Seconds of silence between sentences because the next one was not ready."""
        ends = [start + length for start, length in zip(self.starts, self.lengths, strict=True)]
        return sum(max(0.0, b - a) for a, b in zip(ends, self.starts[1:], strict=False))


async def sentences(pieces: AsyncIterator[str | Reply]) -> AsyncIterator[str]:
    """Each sentence of a streamed answer as soon as the next one begins, or the answer ends."""
    text = ""
    async for piece in pieces:
        if isinstance(piece, Reply):
            continue  # the last item: what it holds was streamed before
        *done, text = re.split(r"(?<=[.!?])\s+", text + piece)
        for sentence in done:
            yield sentence
    if text.strip():
        yield text.strip()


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

    async def receive(self) -> None:
        """Take in what the page sends, until it closes."""
        async for message in self._socket:
            if isinstance(message, bytes):
                self._frames.put_nowait(message)
                continue
            event = json.loads(message)
            if "starts_in" in event:  # seconds until this sentence is heard
                self._starts.append(time.perf_counter() + float(event["starts_in"]))
            else:
                self._played.set()

    async def run(self, client: ModelClient) -> None:
        try:
            async with client.open_session("interviewer", SYSTEM_PROMPT) as session:
                await self._say(self._greeting(), Turn(time.perf_counter()))
                while True:
                    text, turn = await self._listen()
                    await self._show(you=text)
                    await self._say(sentences(session.send(text)), turn)
                    self._turn_done(turn)
        except (CapReached, ModelError) as error:
            await self._show(error=str(error))
            raise

    async def _greeting(self) -> AsyncIterator[str]:
        yield GREETING

    async def _show(self, **message: object) -> None:
        await self._socket.send(json.dumps(message))

    async def _listen(self) -> tuple[str, Turn]:
        """Wait for a whole turn with words in it."""
        while True:
            self._listener.reset()
            await self._show(state="listening")
            stretches: list[asyncio.Task[str]] = []
            turn = Turn(time.perf_counter())
            while not self._listener.turn_over:
                stretch = self._listener.feed(await self._frames.get())
                if self._listener.silence == 0:
                    turn.spoke = time.perf_counter()
                if stretch:
                    stretches.append(asyncio.create_task(self._transcribe_later(stretch)))
            turn.ended = time.perf_counter()
            await self._show(state="thinking")
            text = " ".join(filter(None, await asyncio.gather(*stretches)))
            turn.heard = time.perf_counter()
            if text:  # otherwise it was a noise
                return text, turn

    async def _transcribe_later(self, stretch: bytes) -> str:
        return await asyncio.to_thread(self._transcribe, stretch)

    async def _say(self, answer: AsyncIterator[str], turn: Turn) -> None:
        """Speak each sentence as soon as it is written, and wait until all were heard."""
        self._starts.clear()
        self._played.clear()
        written: asyncio.Queue[str | None] = asyncio.Queue()

        async def write() -> None:
            try:
                async for sentence in answer:
                    turn.written = turn.written or time.perf_counter()
                    written.put_nowait(sentence)
            finally:
                written.put_nowait(None)

        writing = asyncio.create_task(write())
        try:
            while (sentence := await written.get()) is not None:
                start = time.perf_counter()
                sound, seconds = await asyncio.to_thread(self._speak, sentence)
                turn.voiced = turn.voiced or time.perf_counter()
                turn.work.append(time.perf_counter() - start)
                turn.lengths.append(seconds)
                turn.texts.append(sentence)
                await self._show(interviewer=sentence)
                await self._socket.send(sound)
            await writing  # raises what went wrong
        finally:
            writing.cancel()
        if not turn.texts:
            raise ModelError("Claude gave an empty answer")
        await self._show(state="end")
        await self._played.wait()
        turn.starts = list(self._starts)
        while not self._frames.empty():  # what the microphone heard meanwhile
            self._frames.get_nowait()


def report(turns: Sequence[Turn], options: str) -> str:
    """The times as Markdown, for planning/m0-results.md. No words of the conversation."""
    columns = "Silence | Whisper | Claude | Kokoro | Browser | First sound | Question"
    lines = [
        f"Computer: {platform.processor() or platform.machine()}, {platform.platform()}",
        f"Options: {options or 'none'}",
        "",
        "Seconds after the person stopped speaking. The stages add up to the first sound.",
        "",
        f"| Turn | {columns} | Work for 1 s of speech | Gaps |",
        "|---|" + "---|" * 9,
    ]
    table = [(*turn.stages, turn.question, turn.pace, turn.gaps) for turn in turns]
    for number, row in enumerate(table, 1):
        lines.append(f"| {number} | {' | '.join(f'{value:.2f}' for value in row)} |")
    middle = [median(column) for column in zip(*table, strict=True)]
    lines.append(f"| Median | {' | '.join(f'{value:.2f}' for value in middle)} |")
    sound, question = middle[5], middle[6]
    asked = [turn.question for turn in turns]
    slow = quantiles(asked, n=10, method="inclusive")[-1] if len(asked) > 1 else asked[0]
    good = question <= TARGET_QUESTION and slow <= TARGET_QUESTION_P90
    lines += [
        "",
        f"- T-11, first sound: median {sound:.2f} s, target {TARGET_AUDIO:.1f} s: "
        f"{'met' if sound <= TARGET_AUDIO else 'missed'}",
        f"- T-12, question: median {question:.2f} s and p90 {slow:.2f} s, targets "
        f"{TARGET_QUESTION:.1f} s and {TARGET_QUESTION_P90:.1f} s: {'met' if good else 'missed'}",
    ]
    return "\n".join(lines) + "\n"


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

    whisper = bench.load_whisper(slowdown.WHISPER)
    kokoro = bench.open_kokoro(folder, threads)

    def transcribe(sound: bytes) -> str:
        return whisper(numpy.frombuffer(sound, "int16").astype("float32") / 32768)

    def speak(sentence: str) -> tuple[bytes, float]:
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
    parser.add_argument("--full-speed", action="store_true", help="no power saving by Windows")
    parser.add_argument(
        "--silence", type=float, default=TURN_END, help="seconds that end your turn (default: 0.7)"
    )
    args = parser.parse_args(argv)
    if args.silence < CUT:
        parser.error(f"--silence must be at least {CUT}")
    options = " ".join(sys.argv[1:] if argv is None else argv)

    def loop(client: ModelClient, folder: Path) -> None:
        print("Loading the speech models", flush=True)
        slowdown.set_full_speed(args.full_speed)
        transcribe, speak = load_speech(folder / "models", args.threads)
        listener = Listener(load_vad(), args.silence)
        file = folder / f"loop-{datetime.now():%Y%m%d-%H%M%S}.md"
        turns: list[Turn] = []

        def turn_done(turn: Turn) -> None:
            turns.append(turn)
            file.write_text(report(turns, options), encoding="utf-8")  # kept if this one crashes
            names = ("silence", "whisper", "claude", "kokoro", "browser", "first_sound")
            stages = {name: round(s, 3) for name, s in zip(names, turn.stages, strict=True)}
            log_event(logging.INFO, "voice.turn", **stages, pace=round(turn.pace, 2))

        try:
            asyncio.run(
                serve(client, lambda s: Conversation(s, listener, transcribe, speak, turn_done))
            )
        finally:
            if turns:
                print(f"\n{report(turns, options)}\nSaved: {file}")

    return bench.run_script("loop", loop)


if __name__ == "__main__":
    sys.exit(main())
