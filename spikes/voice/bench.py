"""How fast and how accurate the speech models are on this computer (roadmap R24, SPIKE-2).

``python spikes/voice/bench.py record`` records the user reading ``PASSAGES`` aloud.
``python spikes/voice/bench.py run`` measures Whisper on those recordings and Kokoro on
``SENTENCES``, first alone and then while Claude Code and a browser are busy.
"""

import argparse
import asyncio
import logging
import platform
import re
import sys
import textwrap
import threading
import time
import urllib.request
import wave
import webbrowser
from array import array
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any

from interviewer.agent_sdk import AgentSdkClient
from interviewer.config import ConfigError, load_config
from interviewer.logs import log_event, setup_logging
from interviewer.model import ModelClient, ModelError, Reply
from interviewer.model_config import load_model_config
from interviewer.usage import CappedModelClient, CapReached

SIZES = ("small.en", "base.en")
REPEATS = 3
# The wait that ends a turn is 0.6 to 0.8 s of silence (proposal 7). Whisper can work during it,
# so up to about a second adds little to the time until the interviewer answers.
MAX_SECONDS = 1.0
SAME_ACCURACY = 0.01  # word error rates this close count as equal

# Answers like those of an interview, with technical words. No digits and no words that can be
# written in two ways, such as "hash map": those would count as errors of the model.
PASSAGES = (
    "The cache keeps the most recent results, so the second request never reaches the database.",
    "I think it uses a queue, because the worker should not block the main thread.",
    "Every request goes through the gateway first. It checks the token, applies the rate limit, "
    "and only then forwards the call to the right service.",
    "I am not completely sure, but I believe the parser builds a syntax tree and the compiler "
    "walks over it twice.",
    "They chose an asynchronous client because most of the time is spent waiting for the network, "
    "not for the processor.",
    "The scheduler picks the topic with the lowest confidence. When the answer is wrong, it moves "
    "to another branch of the tree instead of asking about more details.",
    "It is a trade between latency and throughput. Larger batches use the hardware better, but "
    "each single user waits longer for a reply.",
    "The migration adds a nullable column, fills it in the background, and only makes it "
    "mandatory once every row has a value. That way the table is never locked for long.",
    "If the interrupt arrives while the model is still streaming, the session cancels the call, "
    "saves the partial transcript, and is ready for the next prompt.",
    "The prior stands for what we expect before the first answer. With every grade the posterior "
    "gets narrower, and the accuracy score is the probability that the sample represents the "
    "whole topic.",
)

# First sentences of an interviewer's turn: speech starts once the first one is ready.
SENTENCES = (
    "That makes sense.",
    "Right, the cache is checked first.",
    "What happens when two requests arrive at the same time?",
    "Good, so why does the worker use a queue instead of calling the service directly?",
    "You said the session is closed after an error, so how does the next question still remember "
    "the earlier answers?",
)
VOICE = "af_heart"
KOKORO_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/"
KOKORO_FILES = ("kokoro-v1.0.onnx", "voices-v1.0.bin")

SAMPLE_RATE = 16_000  # what Whisper works with
MIN_SECONDS = 2.0
RULER = "-" * 72
MIN_PEAK = 1_000  # of 32,767; a quieter recording is most likely the wrong microphone

LOAD_PROMPT = "In at least 1000 words, explain another part of how a database works."


class BenchError(Exception):
    """The benchmark cannot go on. The message is written for the user."""


@dataclass(frozen=True)
class Run:
    """One piece of work that was timed."""

    seconds: float
    audio_seconds: float  # of the recording that was heard, or of the speech that was made
    errors: int = 0
    words: int = 0
    heard: str = ""


def words(text: str) -> list[str]:
    """The words of a text without case and punctuation; a hyphen separates two words."""
    return re.findall(r"[a-z0-9']+", text.lower().replace("\N{RIGHT SINGLE QUOTATION MARK}", "'"))


def word_errors(expected: Sequence[str], heard: Sequence[str]) -> int:
    """The fewest words to change, add or leave out to turn one into the other."""
    row = list(range(len(heard) + 1))
    for i, word in enumerate(expected, 1):
        diagonal, row[0] = row[0], i
        for j, other in enumerate(heard, 1):
            diagonal, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, diagonal + (word != other))
    return row[-1]


def error_rate(runs: Sequence[Run]) -> float:
    return sum(run.errors for run in runs) / sum(run.words for run in runs)


def choose_size(loaded: dict[str, list[Run]]) -> tuple[str, str]:
    """The Whisper size to use, by its runs under load, and why."""
    speed = {size: median(run.seconds for run in runs) for size, runs in loaded.items()}
    errors = {size: error_rate(runs) for size, runs in loaded.items()}
    in_time = [size for size in loaded if speed[size] <= MAX_SECONDS]
    if not in_time:
        size = min(loaded, key=speed.__getitem__)
        return size, f"no size is within {MAX_SECONDS:.1f} s under load; this one is the fastest"
    lowest = min(errors[size] for size in in_time)
    good = [size for size in in_time if errors[size] <= lowest + SAME_ACCURACY]
    size = min(good, key=speed.__getitem__)
    reason = f"the most accurate within {MAX_SECONDS:.1f} s under load"
    if len(good) > 1:
        reason = f"about as accurate as the others within {MAX_SECONDS:.1f} s, and the fastest"
    better = [other for other in loaded if errors[other] < errors[size] - SAME_ACCURACY]
    if better:
        reason += f"; {', '.join(better)} makes fewer errors but is too slow"
    return size, reason


def time_whisper(transcribe: Callable[[Any], str], clips: Sequence[Any]) -> list[Run]:
    """Transcribe the recording of each passage ``REPEATS`` times."""
    transcribe(clips[0])  # the first call is slower, and the app keeps its models loaded
    runs = []
    for _ in range(REPEATS):
        for passage, clip in zip(PASSAGES, clips, strict=True):
            start = time.perf_counter()
            heard = transcribe(clip)
            seconds = time.perf_counter() - start
            expected = words(passage)
            errors = word_errors(expected, words(heard))
            runs.append(Run(seconds, len(clip) / SAMPLE_RATE, errors, len(expected), heard))
    return runs


def time_kokoro(speak: Callable[[str], float]) -> list[Run]:
    """Make the speech of each sentence ``REPEATS`` times. All of it is ready at once."""
    speak(SENTENCES[0])
    runs = []
    for _ in range(REPEATS):
        for sentence in SENTENCES:
            start = time.perf_counter()
            audio_seconds = speak(sentence)
            runs.append(Run(time.perf_counter() - start, audio_seconds))
    return runs


@contextmanager
def claude_answering(client: ModelClient) -> Iterator[None]:
    """Keep Claude Code streaming long answers. Fails if it stopped before the block ended."""
    started, stop = threading.Event(), threading.Event()
    failures: list[Exception] = []

    async def answer_until_stopped() -> None:
        async with client.open_session("interviewer", "You explain how databases work.") as session:
            while not stop.is_set():
                got_text = False
                async for item in session.send(LOAD_PROMPT):
                    if not isinstance(item, Reply):
                        got_text = True
                        started.set()
                        if stop.is_set():
                            await session.interrupt()
                if not got_text:
                    raise ModelError("Claude gave an empty answer, so there was no load")

    def work() -> None:
        try:
            asyncio.run(answer_until_stopped())
        except Exception as error:  # raised again below, in the main thread
            failures.append(error)
        finally:
            started.set()

    thread = threading.Thread(target=work)
    thread.start()
    try:
        started.wait()
        if not failures:
            yield
    finally:
        stop.set()
        thread.join()
    if failures:
        raise failures[0]


def record(folder: Path, again: bool) -> None:
    """Record each passage that has no recording yet, or all of them."""
    import sounddevice

    folder.mkdir(parents=True, exist_ok=True)
    print("Each passage is shown between two lines. Read it aloud as in an interview.")
    for number, passage in enumerate(PASSAGES, 1):
        file = _recording(folder, number)
        if file.exists() and not again:
            print(f"{number} of {len(PASSAGES)}: already recorded")
            continue
        while True:
            print(f"\nPassage {number} of {len(PASSAGES)}. Read this aloud:\n{RULER}")
            print(f"{textwrap.fill(passage, len(RULER))}\n{RULER}")
            input("Press Enter to start recording, then read the passage above. ")
            sound = bytearray()
            try:
                with sounddevice.RawInputStream(
                    samplerate=SAMPLE_RATE,
                    channels=1,
                    dtype="int16",
                    callback=lambda data, *_, sound=sound: sound.extend(data),
                ):
                    input("RECORDING: read it now. Press Enter when you are done. ")
            except sounddevice.PortAudioError as error:
                raise BenchError(f"cannot record from the microphone: {error}") from error
            samples = array("h", bytes(sound))
            if len(samples) < MIN_SECONDS * SAMPLE_RATE:
                print("That was too short. Please read it again.")
            elif max(max(samples), -min(samples)) < MIN_PEAK:
                print("That was almost silent. Check the microphone in Windows, then try again.")
            elif input("Press Enter to keep it, or type r to read it again. ").strip() != "r":
                break
        with wave.open(str(file), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(SAMPLE_RATE)
            out.writeframes(bytes(sound))
    print(f"\nAll recorded, in {folder}. Next: python spikes/voice/bench.py run")


def _recording(folder: Path, number: int) -> Path:
    return folder / f"{number:02}.wav"


def load_clips(folder: Path) -> list[Any]:
    files = [_recording(folder, number) for number in range(1, len(PASSAGES) + 1)]
    missing = sum(not file.exists() for file in files)
    if missing:
        raise BenchError(
            f"{missing} of {len(files)} recordings are missing in {folder}. "
            "Run first: python spikes/voice/bench.py record"
        )
    from faster_whisper import decode_audio

    return [decode_audio(str(file), sampling_rate=SAMPLE_RATE) for file in files]


def load_whisper(size: str) -> Callable[[Any], str]:
    """Loads the model, after downloading it the first time."""
    from faster_whisper import WhisperModel

    try:
        model = WhisperModel(size, device="cpu", compute_type="int8")
    except Exception as error:  # the download raises errors of several libraries
        raise BenchError(f"cannot download or load Whisper {size}: {error}") from error

    def transcribe(clip: Any) -> str:
        segments, _ = model.transcribe(
            clip, language="en", beam_size=1, condition_on_previous_text=False
        )
        return " ".join(segment.text.strip() for segment in segments)

    return transcribe


def load_kokoro(folder: Path) -> Callable[[str], float]:
    """Loads the voice, after downloading it the first time. It returns the seconds of speech."""
    from kokoro_onnx import Kokoro

    folder.mkdir(parents=True, exist_ok=True)
    for name in KOKORO_FILES:
        file = folder / name
        if not file.exists():
            print(f"Downloading {name}", flush=True)
            part = file.with_suffix(".part")
            try:
                urllib.request.urlretrieve(KOKORO_URL + name, part)
            except OSError as error:
                raise BenchError(f"cannot download {KOKORO_URL + name}: {error}") from error
            part.replace(file)
    kokoro = Kokoro(*(str(folder / name) for name in KOKORO_FILES))

    def speak(sentence: str) -> float:
        audio, sample_rate = kokoro.create(sentence, voice=VOICE)
        return len(audio) / float(sample_rate)

    return speak


def run(client: ModelClient, folder: Path) -> str:
    """Measure everything and return the report. All models stay loaded, as in the app."""
    clips = load_clips(folder / "recordings")
    print("Loading the models (the first time they are downloaded, about 1 GB)", flush=True)
    whispers = {size: load_whisper(size) for size in SIZES}
    speak = load_kokoro(folder / "models")

    def measure(load: str) -> dict[str, list[Run]]:
        runs = {}
        for size, transcribe in whispers.items():
            print(f"Measuring Whisper {size}, {load}", flush=True)
            runs[size] = time_whisper(transcribe, clips)
        print(f"Measuring Kokoro, {load}", flush=True)
        runs["Kokoro"] = time_kokoro(speak)
        return runs

    alone = measure("alone")
    webbrowser.open((Path(__file__).parent / "load.html").as_uri())
    input("A browser tab with moving text has opened. Keep it in view and press Enter here. ")
    with claude_answering(client):
        loaded = measure("under load")
    return report(alone, loaded)


def report(alone: dict[str, list[Run]], loaded: dict[str, list[Run]]) -> str:
    """The results as Markdown, for planning/m0-results.md."""
    size, reason = choose_size({size: loaded[size] for size in SIZES})
    lines = [
        f"Computer: {platform.processor() or platform.machine()}, {platform.platform()}",
        "",
        "| Model | Load | Median | Slowest | Per second of audio | Word errors |",
        "|---|---|---|---|---|---|",
    ]
    for name in alone:
        for load, runs in (("alone", alone[name]), ("Claude Code and browser", loaded[name])):
            seconds = [run.seconds for run in runs]
            pace = sum(seconds) / sum(run.audio_seconds for run in runs)
            errors = f"{100 * error_rate(runs):.1f}%" if name in SIZES else "-"
            lines.append(
                f"| {name} | {load} | {median(seconds):.2f} s | {max(seconds):.2f} s "
                f"| {pace:.2f} s | {errors} |"
            )
    lines += ["", f"Whisper size: **{size}** ({reason}).", "", "Passages not heard exactly:", ""]
    for name in SIZES:
        for number, run in enumerate(loaded[name][: len(PASSAGES)], 1):
            if run.errors:
                lines.append(f"- {name}, passage {number}, {run.errors} wrong: {run.heard}")
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Measure the speech models on this computer.")
    commands = parser.add_subparsers(dest="command", required=True)
    recording = commands.add_parser("record", help="record yourself reading the passages")
    recording.add_argument("--again", action="store_true", help="replace earlier recordings")
    commands.add_parser("run", help="measure the models (10 to 30 Claude calls)")
    args = parser.parse_args(argv)
    try:
        config = load_config()
        setup_logging(config.settings)
        folder = config.settings.data_dir / "voice"
        if args.command == "record":
            record(folder / "recordings", args.again)
            return 0
        models = load_model_config(config.config_file.parent if config.config_file else Path.cwd())
        client = CappedModelClient(AgentSdkClient(models), models, config.settings.calls_file)
        log_event(logging.INFO, "voice.bench.start", sizes=SIZES)
        start = time.perf_counter()
        text = run(client, folder)
        file = folder / "bench.md"
        file.write_text(text, encoding="utf-8")
        seconds = round(time.perf_counter() - start, 1)
        log_event(logging.INFO, "voice.bench.end", file=file, seconds=seconds)
        print(f"\n{text}\nSaved: {file}")
    except (BenchError, CapReached, ConfigError, ModelError) as error:
        log_event(logging.ERROR, "voice.bench.failed", reason=type(error).__name__)
        print(f"bench: {error}", file=sys.stderr)
        return 1
    except ImportError as error:
        print(
            f"bench: {error}. Run: python -m pip install -r spikes/voice/requirements.txt",
            file=sys.stderr,
        )
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
