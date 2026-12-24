import asyncio

import pytest
from fake_model import FakeModelClient

from interviewer.model import ModelClient, ModelSession, Reply

SCHEMA = {"type": "object", "properties": {"grade": {"type": "string"}}}


async def read(session: ModelSession, prompt: str) -> list[str | Reply]:
    return [item async for item in session.send(prompt)]


def test_streams_text_then_the_reply_across_one_session() -> None:
    fake = FakeModelClient({"interviewer": [["What is ", "a hash map?"], ["Good."]]})

    async def run(client: ModelClient) -> None:
        async with client.open_session("interviewer", "Ask questions.") as session:
            assert await read(session, "Begin") == [
                "What is ",
                "a hash map?",
                Reply("What is a hash map?"),
            ]
            assert await read(session, "A lookup table") == ["Good.", Reply("Good.")]

    asyncio.run(run(fake))
    assert fake.prompts == [("interviewer", "Begin"), ("interviewer", "A lookup table")]


def test_structured_output_with_two_roles_side_by_side() -> None:
    async def run(client: ModelClient) -> None:
        async with (
            client.open_session("grader", "Grade.", SCHEMA) as grader,
            client.open_session("interviewer", "Ask questions.") as interviewer,
        ):
            graded, asked = await asyncio.gather(read(grader, "x"), read(interviewer, "y"))
        assert graded == [Reply(data={"grade": "Met"})]
        assert asked == ["Next?", Reply("Next?")]

    asyncio.run(run(FakeModelClient({"interviewer": [["Next?"]], "grader": [{"grade": "Met"}]})))


def test_interrupt_ends_the_stream_early_and_the_session_carries_on() -> None:
    async def run(client: ModelClient) -> None:
        async with client.open_session("interviewer", "Ask questions.") as session:
            await session.interrupt()  # idle: must not affect the next answer
            items = []
            async for item in session.send("Begin"):
                items.append(item)
                if item == "two ":
                    await session.interrupt()
            assert items == ["one ", "two ", Reply("one two ", interrupted=True)]
            assert await read(session, "Sorry, go on") == ["four", Reply("four")]

    asyncio.run(run(FakeModelClient({"interviewer": [["one ", "two ", "three"], ["four"]]})))


def test_interrupt_after_the_last_text_still_counts() -> None:
    async def run(client: ModelClient) -> None:
        async with client.open_session("interviewer", "Ask questions.") as session:
            stream = session.send("Begin")
            assert await anext(stream) == "one"
            await session.interrupt()
            assert await anext(stream) == Reply("one", interrupted=True)
            await session.interrupt()  # the Reply ended the call, so this one is idle
            assert await read(session, "Go on") == ["two", Reply("two")]

    asyncio.run(run(FakeModelClient({"interviewer": [["one"], ["two"]]})))


@pytest.mark.parametrize("answer", [["one"], ["one", "two"]])
def test_a_running_stream_stops_when_its_session_closes(answer: list[str]) -> None:
    async def run(client: ModelClient) -> None:
        async with client.open_session("interviewer", "Ask questions.") as session:
            stream = session.send("Begin")
            assert await anext(stream) == "one"
        with pytest.raises(AssertionError, match="closed"):
            await anext(stream)

    asyncio.run(run(FakeModelClient({"interviewer": [answer]})))


def test_interrupt_from_another_task_leaves_no_structured_output() -> None:
    async def run(client: ModelClient) -> None:
        async with client.open_session("grader", "Grade.", SCHEMA) as session:
            items, _ = await asyncio.gather(read(session, "x"), session.interrupt())
        assert items == [Reply(interrupted=True)]

    asyncio.run(run(FakeModelClient({"grader": [{"grade": "Met"}]})))


def test_fake_refuses_what_a_real_session_could_not_do() -> None:
    async def run(client: ModelClient) -> None:
        async with client.open_session("interviewer", "Ask questions.") as session:
            unfinished = session.send("Begin")
            assert await anext(unfinished) == "one"
            with pytest.raises(AssertionError, match="not read to its end"):
                await read(session, "Too soon")
            assert await anext(unfinished) == Reply("one")
            with pytest.raises(AssertionError, match="no scripted answer left for interviewer"):
                await read(session, "More")
        with pytest.raises(AssertionError, match="closed"):
            await read(session, "Too late")
        async with client.open_session("grader", "Grade.", SCHEMA) as session:
            with pytest.raises(AssertionError, match="script a dict"):
                await read(session, "x")

    asyncio.run(run(FakeModelClient({"interviewer": [["one"]], "grader": [["Met"]]})))
