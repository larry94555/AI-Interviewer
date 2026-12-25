"""Measurements made before the interview is built on them (SPIKE-1), run by hand."""

import time
from statistics import median

from interviewer.model import ModelClient, ModelError, ModelSession, Reply

TURNS = 10
SYSTEM_PROMPT = (
    "You interview the user about how hash maps work. When asked for the next question, answer "
    "with that question only: one short sentence, starting with its number (1, 2, 3, ...). When "
    "asked for a long explanation instead, write it in full, without a question."
)
NEXT_QUESTION = "Next question, please."
LONG_ANSWER = "Now a long explanation: in at least 1000 words, how does a hash map work?"


async def session_spike(client: ModelClient) -> None:
    """Print what one session costs to open, what each turn costs, and how fast a turn stops."""
    start = time.perf_counter()  # not monotonic(), which has steps of 16 ms on Windows
    async with client.open_session("interviewer", SYSTEM_PROMPT) as session:
        start_up = time.perf_counter() - start
        print(f"Start up: {start_up:.2f} s", flush=True)
        turns = [await _timed_turn(session, number) for number in range(1, TURNS + 1)]
        stopped = await _timed_interrupt(session)
    print(f"Turn {TURNS + 1}: interrupted, the answer stopped arriving after {stopped:.3f} s")
    later = median(turns[1:])
    print(f"\nFirst turn with start up: {start_up + turns[0]:.2f} s")
    print(f"Later turns: {later:.2f} s (median)")
    print(f"A new session for every turn would add about {start_up:.2f} s to each.")


async def _timed_turn(session: ModelSession, number: int) -> float:
    """Seconds for the whole answer. The question's own number shows that Claude remembers."""
    start = time.perf_counter()
    first_words = None
    reply = None
    async for item in session.send(NEXT_QUESTION):
        if isinstance(item, Reply):
            reply = item
        elif first_words is None:
            first_words = time.perf_counter() - start
    seconds = time.perf_counter() - start
    if first_words is None or reply is None or reply.interrupted or not reply.text.strip():
        raise ModelError(f"turn {number} gave no complete answer, so the measurement failed")
    print(
        f"Turn {number}: first words {first_words:.2f} s, whole answer {seconds:.2f} s: "
        f"{' '.join(reply.text.split())}",
        flush=True,
    )
    return seconds


async def _timed_interrupt(session: ModelSession) -> float:
    """Interrupt an answer at its first words. Seconds until its stream ends.

    That is what this app sees. It does not prove when Claude itself stopped writing.
    """
    interrupted_at = None
    reply = None
    async for item in session.send(LONG_ANSWER):
        if isinstance(item, Reply):
            reply = item
        elif interrupted_at is None:
            interrupted_at = time.perf_counter()
            await session.interrupt()
    seconds = time.perf_counter() - (interrupted_at or 0)
    if interrupted_at is None or reply is None or not reply.interrupted:
        raise ModelError("the long answer was not interrupted, so the measurement failed")
    return seconds
