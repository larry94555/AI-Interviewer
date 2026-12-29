"""Checks with the real Claude made before the interview is built on them, run by hand."""

import secrets
import time
from collections.abc import AsyncIterator
from pathlib import Path
from statistics import median

from interviewer.ask import ROLE, Asked, Exchange, Interviewer, claim_sources
from interviewer.ask import SYSTEM_PROMPT as INTERVIEWER_PROMPT
from interviewer.model import ModelClient, ModelError, ModelSession, Reply
from interviewer.policy import INTERVIEW_POLICY, POLICIES, PolicyRun
from interviewer.tree import TreeError
from interviewer.tree_edit import read_tree

TURNS = 10
SYSTEM_PROMPT = (
    "You interview the user about how hash maps work. When asked for the next question, answer "
    "with that question only: one short sentence, starting with its number (1, 2, 3, ...). When "
    "asked for a long explanation instead, write it in full, without a question."
)
STOP = "stop"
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


async def questions_spike(client: ModelClient, workspace: Path, questions: int) -> None:
    """Ask the user some questions about the content in the console. Nothing of it is saved.

    After each answer it prints what the interview keeps to itself: the claim and the grade, or
    the step if Claude asks about the same claim again.
    """
    folder = workspace.resolve()
    view = read_tree(folder.parent, folder.name)
    if view.problems:
        listed = "".join(f"\n  {problem}" for problem in view.problems)
        raise TreeError(f"The topic tree of {folder.name} must be corrected first:{listed}")
    sources = claim_sources(folder, view.tree)
    claims = {claim.id: claim.text for _, topic in view.tree.walk() for claim in topic.claims}
    run = PolicyRun(POLICIES[INTERVIEW_POLICY], view.tree, secrets.randbelow(2**32), questions)
    print(
        f"Type each answer on one line and press Enter. Only Enter: no answer. To end it, type "
        f"{STOP}.\n"
    )
    async with client.open_session(ROLE, INTERVIEWER_PROMPT) as session:
        interviewer = Interviewer(session, view.tree, sources)
        assert run.move  # a tree without problems has claims to ask about
        asked = await _printed(interviewer.first_question(run.move))
        number = 1
        exchanges: list[Exchange] = []  # about the current claim
        while run.move and number <= questions:
            move = run.move
            # It holds up the event loop, but nothing else runs in it now.
            try:
                answer = input("> ")
            except EOFError:  # Ctrl+Z
                break
            if answer.strip().casefold() == STOP:
                break
            moves = run.next_moves()
            if number == questions:
                moves = dict.fromkeys(moves)  # no further question: Claude says goodbye
            exchanges.append(Exchange(move.claim_id, asked.text, answer, asked.step))
            asked = await _printed(interviewer.next_question(exchanges, moves))
            result = asked.grade or asked.step
            print(f"  [{number}. {result}, for {move.claim_id}: {claims[move.claim_id]}]\n")
            if asked.grade:  # else Claude asked about the same claim again
                run.answer(asked.grade)
                exchanges = []
                number += 1


async def _printed(turn: AsyncIterator[str | Asked]) -> Asked:
    asked = None
    async for item in turn:
        if isinstance(item, Asked):
            asked = item
        else:
            print(item, end="", flush=True)
    print("\n", flush=True)
    assert asked  # else it raised an error
    return asked
