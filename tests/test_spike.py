import asyncio
import re
from pathlib import Path

import pytest
from fake_model import FakeModelClient, ScriptedAnswer

from interviewer import cli
from interviewer.cli import main
from interviewer.model import ModelError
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
    assert re.fullmatch(r"Turn 11: interrupted, stopped after \d+\.\d{3} s", lines[11])
    assert lines[13].startswith("First turn with start up: ")
    assert lines[14].startswith("Later turns: ")
    assert len(lines) == 16


@pytest.mark.parametrize(
    ("script", "message"),
    [([[]], "empty answer in turn 1"), ([*QUESTIONS, []], "nothing to interrupt")],
)
def test_empty_answer_is_an_error(script: list[ScriptedAnswer], message: str) -> None:
    with pytest.raises(ModelError, match=message):
        asyncio.run(session_spike(FakeModelClient({"interviewer": script})))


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
