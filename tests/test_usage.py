import asyncio
import json
from datetime import date
from pathlib import Path

import pytest
from fake_model import FakeModelClient

from interviewer import usage
from interviewer.config import ConfigError, load_config
from interviewer.logs import setup_logging
from interviewer.model import ModelClient, Reply
from interviewer.model_config import load_model_config
from interviewer.usage import CappedModelClient, CapReached, calls_today

HAIKU = "claude-haiku-5-5"  # the interviewer's model
SONNET = "claude-sonnet-5-6"  # the grader's model


def capped(folder: Path, caps: str) -> tuple[CappedModelClient, FakeModelClient]:
    """A new run with these caps, on a fake with plenty of answers."""
    (folder / "models.toml").write_text(caps, encoding="utf-8")
    fake = FakeModelClient({"interviewer": [["Next?"]] * 9, "grader": [["Met"]] * 9})
    return CappedModelClient(fake, load_model_config(folder), folder / "calls.db"), fake


async def ask(client: ModelClient, role: str, times: int = 1) -> None:
    async with client.open_session(role, "Do your job.") as session:
        for number in range(times):
            async for _ in session.send(f"prompt {number}"):
                pass


def test_a_cap_of_3_stops_a_run_before_the_fourth_call(tmp_path: Path) -> None:
    setup_logging(load_config().settings)
    client, fake = capped(tmp_path, "[caps.run]\nall = 3\n")
    with pytest.raises(CapReached) as stop:
        asyncio.run(ask(client, "interviewer", times=4))
    print(f"\n{stop.value}")  # shown by pytest -s
    assert str(stop.value) == (
        "Stopped before the next Claude call: the cap of 3 per run for all models together is "
        f"reached (3 made). To go on, raise all under [caps.run] in {tmp_path / 'models.toml'} "
        "and run again, or start a new run."
    )
    assert len(fake.prompts) == 3
    assert calls_today(tmp_path / "calls.db") == {HAIKU: 3}
    log = load_config().settings.log_file.read_text(encoding="utf-8").splitlines()
    events = [json.loads(line) for line in log]
    counts = [e for e in events if e["event"] == "model.cap.count"]
    assert [(e["model"], e["run"], e["day"]) for e in counts] == [(HAIKU, n, n) for n in (1, 2, 3)]
    assert events[-1]["event"] == "model.cap.reached"
    assert (events[-1]["cap"], events[-1]["limit"]) == ("all per run", 3)


def test_a_run_cap_starts_again_with_a_new_run_and_a_day_cap_does_not(tmp_path: Path) -> None:
    caps = "[caps.run]\nall = 2\n[caps.day]\nall = 3\n"
    asyncio.run(ask(capped(tmp_path, caps)[0], "interviewer", times=2))
    client, fake = capped(tmp_path, caps)
    with pytest.raises(CapReached, match=r"3 per day .*under \[caps.day\].*go on tomorrow"):
        asyncio.run(ask(client, "interviewer", times=2))
    assert len(fake.prompts) == 1


def test_a_day_cap_starts_again_the_next_day(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Clock(date):
        now = date(2026, 12, 24)

        @classmethod
        def today(cls) -> date:  # type: ignore[override]
            return cls.now

    monkeypatch.setattr(usage, "date", Clock)
    client, _ = capped(tmp_path, "[caps.day]\nall = 1\n")
    asyncio.run(ask(client, "interviewer"))
    with pytest.raises(CapReached):
        asyncio.run(ask(client, "interviewer"))
    Clock.now = date(2026, 12, 25)
    asyncio.run(ask(client, "interviewer"))


@pytest.mark.parametrize("period", ["run", "day"])
def test_a_model_cap_counts_only_that_model(tmp_path: Path, period: str) -> None:
    client, fake = capped(tmp_path, f"[caps.{period}]\n{SONNET} = 1\n")
    asyncio.run(ask(client, "interviewer", times=3))
    asyncio.run(ask(client, "grader"))
    with pytest.raises(CapReached, match=f"1 per {period} for {SONNET}"):
        asyncio.run(ask(client, "grader"))
    asyncio.run(ask(client, "interviewer"))
    assert calls_today(tmp_path / "calls.db") == {HAIKU: 4, SONNET: 1}


def test_a_cap_of_0_allows_no_call(tmp_path: Path) -> None:
    client, fake = capped(tmp_path, f"[caps.run]\n{HAIKU} = 0\n")
    with pytest.raises(CapReached):
        asyncio.run(ask(client, "interviewer"))
    assert fake.prompts == []


def test_two_runs_at_once_share_the_day_cap(tmp_path: Path) -> None:
    caps = "[caps.day]\nall = 3\n"
    first, _ = capped(tmp_path, caps)
    second, _ = capped(tmp_path, caps)
    first.count_call(HAIKU)
    second.count_call(HAIKU)
    first.count_call(HAIKU)
    with pytest.raises(CapReached):
        second.count_call(HAIKU)


def test_without_caps_calls_are_still_counted(tmp_path: Path) -> None:
    client, _ = capped(tmp_path, "")
    asyncio.run(ask(client, "interviewer", times=5))
    assert calls_today(tmp_path / "calls.db") == {HAIKU: 5}


def test_streams_and_interrupts_pass_through(tmp_path: Path) -> None:
    async def run(client: ModelClient) -> None:
        async with client.open_session("interviewer", "Ask questions.") as session:
            stream = session.send("Begin")
            assert await anext(stream) == "Next?"
            await session.interrupt()
            assert await anext(stream) == Reply("Next?", interrupted=True)

    asyncio.run(run(capped(tmp_path, "")[0]))


def test_no_call_is_made_when_the_counts_cannot_be_used(tmp_path: Path) -> None:
    client, fake = capped(tmp_path, "")
    (tmp_path / "calls.db").write_text("not a database, " * 100, encoding="utf-8")
    with pytest.raises(ConfigError, match="cannot use the Claude call counts in .*calls.db"):
        asyncio.run(ask(client, "interviewer"))
    assert fake.prompts == []
