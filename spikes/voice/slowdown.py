"""Why speech gets slow while Claude Code and a browser are busy (roadmap R24a, SPIKE-2).

``python spikes/voice/slowdown.py`` measures Whisper and the Kokoro voice with each part of the
load by itself and with both, and with Windows kept from slowing this program down. It names the
fastest setting of the voice. Needs the recordings of ``bench.py record``.
"""

import ctypes
import logging
import platform
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from statistics import fmean, median
from typing import Any

import bench
from bench import Activity, BenchError

from interviewer.logs import log_event
from interviewer.model import ModelClient

WHISPER = "base.en"  # chosen in R24
# Threads for the voice. 0: the library decides, one per core. The laptop has 4 fast cores and 8
# slow ones, and work that is split evenly over both waits for the slow ones.
THREADS = (0, 4)
BOTH = "Claude and browser"
ATTEMPTS = 3  # at each row, when the load was not there all the time


@dataclass(frozen=True)
class Row:
    load: str
    full_speed: bool
    whisper: float  # median seconds for a passage
    paces: tuple[float, ...]  # seconds of work for a second of speech, for each of THREADS
    processor: float | None  # average speed, in percent of its base speed; None: unavailable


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


class CounterValue(ctypes.Structure):  # PDH_FMT_COUNTERVALUE
    _fields_ = [("status", ctypes.c_ulong), ("value", ctypes.c_double)]


@contextmanager
def processor_speed() -> Iterator[Callable[[], float | None]]:
    """A function that gives the processor's average speed since the block began, if known."""
    if sys.platform != "win32":
        yield lambda: None
        return
    with counted_speed(ctypes.WinDLL("pdh")) as average:
        yield average


@contextmanager
def counted_speed(pdh: Any, every: float = 1.0) -> Iterator[Callable[[], float | None]]:
    """``processor_speed`` from Windows' performance counters. Failed steps are logged.

    Read every second, because Windows cannot work out the average of a minute or more: its
    count overflows (0x800007D6, seen on the laptop).
    """
    query, counter = ctypes.c_void_p(), ctypes.c_void_p()
    speeds: list[float] = []
    failures: set[tuple[str, str]] = set()
    end = threading.Event()

    def good(step: str, status: int) -> bool:
        if status:
            failures.add((step, f"0x{status & 0xFFFFFFFF:08X}"))
        return not status

    def collect() -> bool:
        return good("collect", pdh.PdhCollectQueryData(query))

    def read() -> None:
        value = CounterValue()
        # A double (0x200) that may be over 100 (0x8000): a processor can exceed its base speed.
        if (
            collect()
            and good(
                "format",
                pdh.PdhGetFormattedCounterValue(counter, 0x8200, None, ctypes.byref(value)),
            )
            # 1 is new data, which is as valid as 0
            and good("value", 0 if value.status == 1 else value.status)
        ):
            speeds.append(float(value.value))

    def read_on() -> None:
        while not end.wait(every):
            read()

    path = r"\Processor Information(_Total)\% Processor Performance"
    opened = good("open", pdh.PdhOpenQueryW(None, None, ctypes.byref(query)))
    reader = threading.Thread(target=read_on, daemon=True)
    try:
        if (
            opened
            and good("add", pdh.PdhAddEnglishCounterW(query, path, None, ctypes.byref(counter)))
            and collect()
        ):
            reader.start()
        yield lambda: fmean(speeds) if speeds else None
    finally:
        end.set()
        if reader.ident:
            reader.join()
        if opened:
            pdh.PdhCloseQuery(query)
        for step, status in sorted(failures):
            level = logging.INFO if speeds else logging.WARNING  # only some readings were lost
            log_event(level, "voice.processor.unavailable", step=step, status=status)


def pace(runs: Sequence[bench.Run]) -> float:
    return sum(run.seconds for run in runs) / sum(run.audio_seconds for run in runs)


def measure(client: ModelClient, folder: Path, rows: list[Row], evidence: list[str]) -> None:
    """Add the rows of the table, and the signs that the load was there."""
    clips = bench.load_clips(folder / "recordings")
    print("Loading the models (the first time they are downloaded)", flush=True)
    transcribe = bench.load_whisper(WHISPER)
    models = folder / "models"
    voices = {
        f"Kokoro, {threads or 'default'} threads": bench.load_kokoro(models, threads)
        for threads in THREADS
    }

    def add(load: str, *activities: Activity, full_speed: bool = False) -> None:
        """A row, or none when the load was missing in each attempt: the others still count."""
        for _ in range(ATTEMPTS):
            try:
                row, signs = measure_row(load, activities, full_speed)
            except BenchError as error:
                print(f"Not counted: {error}", flush=True)
                evidence.append(f"- {load}, not counted: {error}")
            else:
                rows.append(row)
                evidence.extend(signs)
                return

    def measure_row(
        load: str, activities: Sequence[Activity], full_speed: bool
    ) -> tuple[Row, list[str]]:
        signs: list[str] = []
        name = f"{load}, full speed" if full_speed else load
        print(f"Measuring: {name}", flush=True)
        set_full_speed(full_speed)

        def checked(model: str, work: Callable[[], list[bench.Run]]) -> list[bench.Run]:
            """Each model by itself: the load must be there for all of them."""
            start = time.perf_counter()
            runs = work()
            end = time.perf_counter()
            for activity in activities:
                signs.append(f"- {name}, {model}: {activity.check(start, end)}")
            return runs

        with processor_speed() as speed:
            heard = checked("Whisper", lambda: bench.time_whisper(transcribe, clips, repeats=1))
            paces = tuple(
                pace(checked(voice, partial(bench.time_kokoro, speak, repeats=2)))
                for voice, speak in voices.items()
            )
            processor = speed()
        whisper = median(run.seconds for run in heard)
        return Row(load, full_speed, whisper, paces, processor), signs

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
        add("alone, again")  # shows whether the laptop drifted, though not why
    finally:
        set_full_speed(False)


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
        processor = "unavailable" if row.processor is None else f"{row.processor:.0f}%"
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
    lines.append("")
    if choices:
        fastest, threads, full_speed = min(choices)
        lines.append(
            f"Fastest voice with both: {fastest:.2f} s for each second of speech, with "
            f"{f'{threads} threads' if threads else 'the default threads'} and full speed "
            f"{'on' if full_speed else 'off'}."
        )
        if fastest >= 1:
            lines.append("No setting keeps up with speech under this load.")
    else:
        lines.append(f"No fastest voice: '{BOTH}' could not be measured.")
    lines += ["", "Signs of the load:", "", *evidence]
    return "\n".join(lines) + "\n"


def slowdown(client: ModelClient, folder: Path) -> None:
    rows: list[Row] = []
    evidence: list[str] = []
    try:
        measure(client, folder, rows, evidence)
    finally:  # what was measured before a failure is still worth having
        if rows:
            text = report(rows, evidence)
            file = folder / "slowdown.md"
            file.write_text(text, encoding="utf-8")
            print(f"\n{text}\nSaved: {file}")


if __name__ == "__main__":
    sys.exit(bench.run_script("slowdown", slowdown))
