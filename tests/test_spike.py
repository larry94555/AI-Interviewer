import asyncio
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from fake_model import FakeModelClient, ScriptedAnswer

from interviewer import cli
from interviewer.cli import main
from interviewer.model import ModelError, Reply
from interviewer.spike import LONG_ANSWER, NEXT_QUESTION, session_spike

QUESTIONS: list[ScriptedAnswer] = [[f"{n}. What is ", f"part\n{n}?"] for n in range(1, 11)]


def test_times_ten_turns_and_an_interrupt_in_one_session(
    capsys: pytest.CaptureFixture[str],
) -> None:
    client = FakeModelClient({"interviewer": [*QUESTIONS, ["A hash map ", "never printed"]]})
    asyncio.run(session_spike(client))
    prompts = [prompt for _, prompt in client.prompts]
    assert prompts == [NEXT_QUESTION] * 10 + [LONG_ANSWER]
    lines = capsys.readouterr().out.splitlines()
    assert re.fullmatch(r"Start up: \d+\.\d\d s", lines[0])
    assert re.fullmatch(
        r"Turn 10: first words \d+\.\d\d s, whole answer \d+\.\d\d s: 10\. What is part 10\?",
        lines[10],
    )
    assert re.fullmatch(
        r"Turn 11: interrupted, the answer stopped arriving after \d+\.\d{3} s", lines[11]
    )
    assert lines[13].startswith("First turn with start up: ")
    assert lines[14].startswith("Later turns: ")
    assert len(lines) == 16


@pytest.mark.parametrize(
    ("script", "message"),
    [([[]], "turn 1 gave no complete answer"), ([*QUESTIONS, []], "was not interrupted")],
)
def test_empty_answer_is_an_error(script: list[ScriptedAnswer], message: str) -> None:
    with pytest.raises(ModelError, match=message):
        asyncio.run(session_spike(FakeModelClient({"interviewer": script})))


class BrokenClient:
    """Its interrupt does nothing, and each prompt's stream ends with what the test gives."""

    def __init__(self, turn_end: list[Reply], long_end: list[Reply]) -> None:
        self.ends = {NEXT_QUESTION: turn_end, LONG_ANSWER: long_end}

    @asynccontextmanager
    async def open_session(
        self,
        role: str,
        system_prompt: str,
        schema: dict[str, Any] | None = None,
        read_folder: Path | None = None,
        before_call: Callable[[bool], Awaitable[object]] | None = None,
    ) -> AsyncIterator["BrokenClient"]:
        yield self

    async def send(self, prompt: str) -> AsyncIterator[str | Reply]:
        yield "1. What?"
        for reply in self.ends[prompt]:
            yield reply

    async def interrupt(self) -> None:
        pass


DONE = Reply("1. What?")


@pytest.mark.parametrize(
    ("turn_end", "long_end", "message"),
    [
        ([], [], "turn 1 gave no complete answer"),
        ([Reply("1.", interrupted=True)], [], "turn 1 gave no complete answer"),
        ([Reply(" ")], [], "turn 1 gave no complete answer"),
        ([DONE], [DONE], "was not interrupted"),
        ([DONE], [], "was not interrupted"),
    ],
)
def test_unproven_measurement_is_an_error(
    capsys: pytest.CaptureFixture[str],
    turn_end: list[Reply],
    long_end: list[Reply],
    message: str,
) -> None:
    with pytest.raises(ModelError, match=message):
        asyncio.run(session_spike(BrokenClient(turn_end, long_end)))
    assert "Turn 11" not in capsys.readouterr().out


def test_command_stops_at_a_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "models.toml").write_text("[caps.run]\nall = 3\n", "utf-8")
    fake = FakeModelClient({"interviewer": QUESTIONS})
    monkeypatch.setattr(cli, "AgentSdkClient", lambda models: fake)
    assert main(["spike", "session"]) == 1
    output = capsys.readouterr()
    assert "Turn 3: " in output.out and "Turn 4: " not in output.out
    assert "the cap of 3 per run" in output.err
    assert len(fake.prompts) == 3
