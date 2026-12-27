"""Why speech gets slow while Claude Code and a browser are busy (roadmap R24a, SPIKE-2).

``python spikes/voice/slowdown.py`` measures Whisper and the Kokoro voice with each part of the
load by itself and with both, and with Windows kept from slowing this program down. It names the
fastest setting of the voice. Needs the recordings of ``bench.py record``.
"""

import ctypes
import platform
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from statistics import median

import bench
from bench import Activity, BenchError

from interviewer.model import ModelClient

WHISPER = "base.en"  # chosen in R24
# Threads for the voice. 0: the library decides, one per core. The laptop has 4 fast cores and 8
# slow ones, and work that is split evenly over both waits for the slow ones.
THREADS = (0, 4)
BOTH = "Claude and browser"


@dataclass(frozen=True)
class Row:
    load: str
    full_speed: bool
    whisper: float  # median seconds for a passage
    paces: tuple[float, ...]  # seconds of work for a second of speech, for each of THREADS
    processor: float | None  # average speed, in percent of the processor's base speed


def set_full_speed(on: bool) -> None:
    """Forbid Windows to save power on this program, or let Windows decide again."""
    if sys.platform != "win32":
        return

    class PowerThrottling(ctypes.Structure):  # PROCESS_POWER_THROTTLING_STATE
        _fields_ = [(name, ctypes.c_ulong) for name in ("version", "control", "state")]

    # Control 1 with state 0: execution speed throttling is off. Control 0: Windows decides.
    state = PowerThrottling(1, 1 if on else 0, 0)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    process = ctypes.c_void_p(kernel.GetCurrentProcess())
    size = ctypes.sizeof(state)
    if not kernel.SetProcessInformation(process, 4, ctypes.byref(state), size):
        raise BenchError(f"Windows refused full speed: error {ctypes.get_last_error()}")


@contextmanager
def processor_speed() -> Iterator[Callable[[], float | None]]:
    """A function that gives the processor's average speed since the block began."""
    if sys.platform != "win32":
        yield lambda: None
        return

    class Value(ctypes.Structure):  # PDH_FMT_COUNTERVALUE
        _fields_ = [("status", ctypes.c_ulong), ("value", ctypes.c_double)]

    pdh = ctypes.WinDLL("pdh")
    query, counter = ctypes.c_void_p(), ctypes.c_void_p()
    path = r"\Processor Information(_Total)\% Processor Performance"
    pdh.PdhOpenQueryW(None, None, ctypes.byref(query))
    pdh.PdhAddEnglishCounterW(query, path, None, ctypes.byref(counter))
    pdh.PdhCollectQueryData(query)

    def average() -> float | None:
        value = Value()
        pdh.PdhCollectQueryData(query)
        # A double (0x200) that may be over 100 (0x8000): a processor can exceed its base speed.
        failed = pdh.PdhGetFormattedCounterValue(counter, 0x8200, None, ctypes.byref(value))
        return None if failed else float(value.value)

    try:
        yield average
    finally:
        pdh.PdhCloseQuery(query)


def pace(runs: Sequence[bench.Run]) -> float:
    return sum(run.seconds for run in runs) / sum(run.audio_seconds for run in runs)


def measure(client: ModelClient, folder: Path) -> tuple[list[Row], list[str]]:
    """The rows of the table, and the signs that the load was there."""
    clips = bench.load_clips(folder / "recordings")
    print("Loading the models (the first time they are downloaded)", flush=True)
    transcribe = bench.load_whisper(WHISPER)
    models = folder / "models"
    voices = [bench.load_kokoro(models, threads) for threads in THREADS]
    rows: list[Row] = []
    evidence: list[str] = []

    def add(load: str, *activities: Activity, full_speed: bool = False) -> None:
        name = f"{load}, full speed" if full_speed else load
        print(f"Measuring: {name}", flush=True)
        set_full_speed(full_speed)
        start = time.perf_counter()
        with processor_speed() as speed:
            heard = bench.time_whisper(transcribe, clips, repeats=1)
            paces = tuple(pace(bench.time_kokoro(speak, repeats=2)) for speak in voices)
            processor = speed()
        end = time.perf_counter()
        whisper = median(run.seconds for run in heard)
        rows.append(Row(load, full_speed, whisper, paces, processor))
        evidence.extend(f"- {name}: {activity.check(start, end)}" for activity in activities)

    try:
        add("alone")
        with bench.claude_answering(client) as claude:
            add("Claude", claude)
        with bench.browser_busy() as browser:
            add("browser", browser)
            add("browser", browser, full_speed=True)
            with bench.claude_answering(client) as claude:
                add(BOTH, claude, browser)
                add(BOTH, claude, browser, full_speed=True)
        add("alone, again")  # slower than the first time: the laptop got hot
    finally:
        set_full_speed(False)
    return rows, evidence


def report(rows: Sequence[Row], evidence: Sequence[str]) -> str:
    """The table as Markdown, for planning/m0-results.md, and the fastest setting of the voice."""
    lines = [
        f"Computer: {platform.processor() or platform.machine()}, {platform.platform()}",
        "",
        "Whisper: median for a passage. Kokoro: seconds of work for each second of speech.",
        "",
        "| Load | Full speed | Whisper | Kokoro | Kokoro, 4 threads | Processor |",
        "|---|---|---|---|---|---|",
    ]
    for row in rows:
        paces = " | ".join(f"{value:.2f} s" for value in row.paces)
        processor = "-" if row.processor is None else f"{row.processor:.0f}%"
        lines.append(
            f"| {row.load} | {'yes' if row.full_speed else 'no'} | {row.whisper:.2f} s "
            f"| {paces} | {processor} |"
        )
    choices = [
        (value, threads, row.full_speed)
        for row in rows
        if row.load == BOTH
        for value, threads in zip(row.paces, THREADS, strict=True)
    ]
    fastest, threads, full_speed = min(choices)
    lines += [
        "",
        f"Fastest voice with both: {fastest:.2f} s for each second of speech, with "
        f"{f'{threads} threads' if threads else 'the default threads'} and full speed "
        f"{'on' if full_speed else 'off'}.",
    ]
    if fastest >= 1:
        lines.append("No setting keeps up with speech under this load.")
    lines += ["", "Signs of the load:", "", *evidence]
    return "\n".join(lines) + "\n"


def slowdown(client: ModelClient, folder: Path) -> None:
    text = report(*measure(client, folder))
    file = folder / "slowdown.md"
    file.write_text(text, encoding="utf-8")
    print(f"\n{text}\nSaved: {file}")


if __name__ == "__main__":
    sys.exit(bench.run_script("slowdown", slowdown))
