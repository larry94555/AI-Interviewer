"""Measurements made before the interview is built on them (SPIKE-1), run by hand."""

import time
from statistics import median

from interviewer.model import ModelClient, ModelError, ModelSession, Reply

TURNS = 10
SYSTEM_PROMPT = (
    "You interview the user about how hash maps work. Answer every message with your next "
    "question only: one short sentence, starting with its number (1, 2, 3, ...)."
)
NEXT_QUESTION = "Next question, please."
LONG_ANSWER = "Stop asking. Explain in at least 1000 words how a hash map works."


async def session_spike(client: ModelClient) -> None:
    """Print what one session costs to open, what each turn costs, and how fast a turn stops."""
    start = time.perf_counter()  # not monotonic(), which has steps of 16 ms on Windows
    async with client.open_session("interviewer", SYSTEM_PROMPT) as session:
        start_up = time.perf_counter() - start
        print(f"Start up: {start_up:.2f} s", flush=True)
        turns = [await _timed_turn(session, number) for number in range(1, TURNS + 1)]
        stopped = await _timed_interrupt(session)
    print(f"Turn {TURNS + 1}: interrupted, stopped after {stopped:.3f} s")
    later = median(turns[1:])
    print(f"\nFirst turn with start up: {start_up + turns[0]:.2f} s")
    print(f"Later turns: {later:.2f} s (median)")
    print(f"A new session for every turn would add about {start_up:.2f} s to each.")


async def _timed_turn(session: ModelSession, number: int) -> float:
    """Seconds for the whole answer. The question's own number shows that Claude remembers."""
    start = time.perf_counter()
    first_words = None
    answer = ""
    async for item in session.send(NEXT_QUESTION):
        if isinstance(item, Reply):
            answer = item.text
        elif first_words is None:
            first_words = time.perf_counter() - start
    seconds = time.perf_counter() - start
    if first_words is None:
        raise ModelError(f"Claude gave an empty answer in turn {number}")
    print(
        f"Turn {number}: first words {first_words:.2f} s, whole answer {seconds:.2f} s: "
        f"{' '.join(answer.split())}",
        flush=True,
    )
    return seconds


async def _timed_interrupt(session: ModelSession) -> float:
    """Interrupt an answer at its first words. Seconds until the session is free again."""
    interrupted_at = None
    async for item in session.send(LONG_ANSWER):
        if interrupted_at is None and not isinstance(item, Reply):
            interrupted_at = time.perf_counter()
            await session.interrupt()
    if interrupted_at is None:
        raise ModelError("Claude gave an empty answer, so there was nothing to interrupt")
    return time.perf_counter() - interrupted_at
