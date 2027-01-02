import asyncio
import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path

import pytest
from fake_model import FakeModelClient

from interviewer import usage
from interviewer.config import ConfigError, load_config
from interviewer.logs import setup_logging
from interviewer.model import ModelClient, ModelSession, Reply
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


class Clock(date):
    now = date(2026, 12, 24)

    @classmethod
    def today(cls) -> date:  # type: ignore[override]
        return cls.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> type[Clock]:
    monkeypatch.setattr(Clock, "now", date(2026, 12, 24))
    monkeypatch.setattr(usage, "date", Clock)
    return Clock


def test_a_day_cap_starts_again_the_next_day(tmp_path: Path, clock: type[Clock]) -> None:
    client, _ = capped(tmp_path, "[caps.day]\nall = 1\n")
    asyncio.run(ask(client, "interviewer"))
    with pytest.raises(CapReached):
        asyncio.run(ask(client, "interviewer"))
    clock.now = date(2026, 12, 25)
    asyncio.run(ask(client, "interviewer"))


def test_a_call_counts_on_the_day_its_stream_is_first_read(
    tmp_path: Path, clock: type[Clock]
) -> None:
    client, fake = capped(tmp_path, "[caps.day]\nall = 1\n")

    async def run() -> None:
        async with client.open_session("interviewer", "Ask questions.") as session:
            session.send("never read")
            stream = session.send("read tomorrow")
            assert calls_today(tmp_path / "calls.db") == {}
            clock.now = date(2026, 12, 25)
            assert [item async for item in stream] == ["Next?", Reply("Next?")]
            with pytest.raises(CapReached):
                await anext(session.send("one too many"))

    asyncio.run(run())
    assert fake.prompts == [("interviewer", "read tomorrow")]
    assert calls_today(tmp_path / "calls.db") == {HAIKU: 1}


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


@contextmanager
def another_run_holds(calls_file: Path) -> Iterator[sqlite3.Connection]:
    with closing(sqlite3.connect(calls_file, isolation_level=None)) as other:
        other.execute("BEGIN IMMEDIATE")
        yield other


@pytest.mark.alone
def test_waiting_for_another_run_does_not_hold_up_the_event_loop(tmp_path: Path) -> None:
    client, _ = capped(tmp_path, "")

    async def run() -> None:
        with another_run_holds(tmp_path / "calls.db") as other:
            call = asyncio.create_task(ask(client, "interviewer"))
            longest = 0.0
            for _ in range(15):
                start = time.monotonic()
                await asyncio.sleep(0.02)
                longest = max(longest, time.monotonic() - start)
            assert longest < 0.25  # with a blocking wait it is the whole lock wait, 5 s
            assert not call.done()
            other.execute("COMMIT")
            await call

    asyncio.run(run())
    assert calls_today(tmp_path / "calls.db") == {HAIKU: 1}


def test_an_interrupt_while_waiting_for_another_run_stops_the_call(tmp_path: Path) -> None:
    client, fake = capped(tmp_path, "")

    async def run() -> None:
        async with client.open_session("interviewer", "Ask questions.") as session:

            async def read() -> list[str | Reply]:
                return [item async for item in session.send("Begin")]

            with another_run_holds(tmp_path / "calls.db"):
                call = asyncio.create_task(read())
                await asyncio.sleep(0.05)
                await session.interrupt()
                assert await call == [Reply(interrupted=True)]
            assert await read() == ["Next?", Reply("Next?")]

    asyncio.run(run())
    assert len(fake.prompts) == 1
    assert calls_today(tmp_path / "calls.db") == {HAIKU: 1}


def test_a_closed_session_counts_nothing(tmp_path: Path) -> None:
    client, fake = capped(tmp_path, "")

    async def read(session: ModelSession) -> list[str | Reply]:
        return [item async for item in session.send("Begin")]

    async def run() -> None:
        with another_run_holds(tmp_path / "calls.db"):
            async with client.open_session("interviewer", "Ask questions.") as session:
                waiting = asyncio.create_task(read(session))
                await asyncio.sleep(0.05)
        for call in (waiting, read(session)):  # one that was waiting, one that starts too late
            with pytest.raises(RuntimeError, match="the session is closed"):
                await call

    asyncio.run(run())
    assert fake.prompts == []
    assert calls_today(tmp_path / "calls.db") == {}


def test_no_call_is_made_when_another_run_never_lets_go(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(usage, "LOCK_WAIT_S", 0.05)
    client, fake = capped(tmp_path, "")
    with another_run_holds(tmp_path / "calls.db"):
        with pytest.raises(ConfigError, match="database is locked"):
            asyncio.run(ask(client, "interviewer"))
    assert fake.prompts == []


def test_a_call_that_has_started_is_counted_above_the_cap_too(tmp_path: Path) -> None:
    client, _ = capped(tmp_path, "[caps.run]\nall = 1\n")
    client.count_call(HAIKU)
    with pytest.raises(CapReached):
        client.count_call(HAIKU)
    assert calls_today(tmp_path / "calls.db").total() == 1
    with pytest.raises(CapReached):
        client.count_call(HAIKU, started=True)
    assert calls_today(tmp_path / "calls.db").total() == 2
