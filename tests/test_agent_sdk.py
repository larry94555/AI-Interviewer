import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any

import claude_agent_sdk as sdk
import pytest
from pydantic import BaseModel

from interviewer import agent_sdk
from interviewer.agent_sdk import AgentSdkClient
from interviewer.cli import main
from interviewer.config import Settings
from interviewer.logs import setup_logging
from interviewer.model import ModelError, Reply, UnusableAnswer
from interviewer.model_config import load_model_config
from interviewer.read_guard import ReadGuard
from interviewer.usable import ask_usable
from interviewer.usage import CapReached

PLAN = {"apiProvider": "firstParty", "subscriptionType": "Claude Max"}
HAIKU = "claude-haiku-5-5"
ADDRESS_VARIABLES = ("ANTHROPIC_BASE_URL", "ANTHROPIC_UNIX_SOCKET")


def delta(**fields: Any) -> sdk.StreamEvent:
    return sdk.StreamEvent("u", "s", {"type": "content_block_delta", "delta": fields})


def text(piece: str) -> sdk.StreamEvent:
    return delta(type="text_delta", text=piece)


def result(**fields: Any) -> sdk.ResultMessage:
    usage = {"input_tokens": 12, "output_tokens": 9, "service_tier": "standard"}
    values: dict[str, Any] = {"subtype": "success", "is_error": False, "usage": usage, **fields}
    return sdk.ResultMessage(
        duration_ms=1, duration_api_ms=1, num_turns=1, session_id="s", **values
    )


ANSWER = [
    delta(type="thinking_delta", thinking="hmm"),
    text("A hash map "),
    text("maps."),
    result(),
]


class FakeSdk:
    """Stands in for ``ClaudeSDKClient``: plays back SDK messages, one list per prompt."""

    def __init__(self) -> None:
        self.account: dict[str, Any] = PLAN
        self.answers: list[list[Any]] = []  # an exception in a list is raised
        self.connect_error: Exception | None = None
        self.info_error: Exception | None = None
        self.options = sdk.ClaudeAgentOptions()
        self.calls: list[str] = []

    def __call__(self, options: sdk.ClaudeAgentOptions) -> "FakeSdk":
        self.options = options
        return self

    async def connect(self) -> None:
        if self.connect_error:
            raise self.connect_error

    async def get_server_info(self) -> dict[str, Any]:
        if self.info_error:
            raise self.info_error
        return {"account": self.account}

    async def query(self, prompt: str) -> None:
        self.calls.append(f"query {prompt}")

    async def receive_response(self) -> AsyncIterator[Any]:
        for message in self.answers.pop(0):
            if isinstance(message, Exception):
                raise message
            yield message

    async def interrupt(self) -> None:
        self.calls.append("interrupt")

    async def disconnect(self) -> None:
        self.calls.append("disconnect")


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeSdk:
    fake = FakeSdk()
    monkeypatch.setattr(agent_sdk, "ClaudeSDKClient", fake)
    for variable in ADDRESS_VARIABLES:
        monkeypatch.delenv(variable, raising=False)
    return fake


def events(tmp_path: Path) -> list[dict[str, Any]]:
    log = tmp_path / "ai-interviewer-data" / "logs" / "interviewer.log"
    lines = [json.loads(line) for line in log.read_text("utf-8").splitlines()]
    return [line for line in lines if line["event"].startswith("model.")]


def ask(
    tmp_path: Path,
    *prompts: str,
    schema: dict[str, Any] | None = None,
    read_folder: Path | None = None,
    before_call: Callable[[bool], Awaitable[object]] | None = None,
) -> list[Any]:
    """Everything that each prompt's stream gave, in one session."""
    setup_logging(Settings(tmp_path / "ai-interviewer-data", "ERROR", "INFO"))

    async def run() -> list[Any]:
        client = AgentSdkClient(load_model_config(tmp_path))
        opening = client.open_session("interviewer", "Be brief.", schema, read_folder, before_call)
        async with opening as session:
            return [[item async for item in session.send(prompt)] for prompt in prompts]

    return asyncio.run(run())


def test_streams_text_then_the_reply_and_logs_the_call(tmp_path: Path, fake: FakeSdk) -> None:
    fake.answers = [ANSWER, [text("Yes."), result()]]
    assert ask(tmp_path, "What?", "Sure?") == [
        ["A hash map ", "maps.", Reply("A hash map maps.")],
        ["Yes.", Reply("Yes.")],
    ]
    assert fake.calls == ["query What?", "query Sure?", "disconnect"]
    _, opened, start, first, end = events(tmp_path)[:5]
    assert [line["event"] for line in (opened, start, first, end)] == [
        "model.session.open",
        "model.call.start",
        "model.call.first_token",
        "model.call.end",
    ]
    closed = events(tmp_path)[-1]
    assert (closed["event"], closed["role"], closed["calls"]) == (
        "model.session.close",
        "interviewer",
        2,
    )
    assert opened["seconds"] >= 0 and closed["seconds"] >= end["seconds"]
    assert (start["role"], start["model"]) == ("interviewer", HAIKU)
    assert 0 <= first["seconds"] <= end["seconds"]
    assert end["usage"]["output_tokens"] == 9
    assert "What?" not in json.dumps(events(tmp_path))


def test_reply_holds_the_tokens_used(tmp_path: Path, fake: FakeSdk) -> None:
    fake.answers = [ANSWER, [result(usage=None)]]
    (*_, reply), (nothing,) = ask(tmp_path, "What?", "Sure?")
    assert (reply.usage["input_tokens"], reply.usage["output_tokens"]) == (12, 9)
    assert reply.usage["cache_read_input_tokens"] == 0
    assert nothing.usage.total() == 0


def test_claude_code_runs_as_a_plain_model(tmp_path: Path, fake: FakeSdk) -> None:
    fake.answers = [ANSWER]
    ask(tmp_path, "What?")
    options = fake.options
    assert (options.model, options.system_prompt) == (HAIKU, "Be brief.")
    assert options.include_partial_messages and options.verbatim_prompts
    assert (options.tools, options.setting_sources, options.strict_mcp_config) == ([], [], True)
    assert options.extra_args == {"no-session-persistence": None}
    assert options.env == {
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
        "CLAUDE_CODE_DISABLE_TERMINAL_TITLE": "1",
        "CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK": "1",
        "CLAUDE_CODE_DISABLE_MODEL_ACCESS_FALLBACK": "1",
    }
    assert options.output_format is None
    assert (options.hooks, options.cwd, options.permission_mode) == (None, None, None)


def test_with_a_folder_it_gets_only_guarded_read_tools(tmp_path: Path, fake: FakeSdk) -> None:
    fake.answers = [ANSWER]
    ask(tmp_path, "What?", read_folder=tmp_path / "x" / "..")
    options = fake.options
    assert options.tools == ["Read", "Grep", "Glob"]
    assert (options.cwd, options.permission_mode) == (tmp_path.resolve(), "dontAsk")
    assert (options.allowed_tools, options.add_dirs, options.setting_sources) == ([], [], [])
    assert options.hooks is not None and list(options.hooks) == ["PreToolUse"]
    (matcher,) = options.hooks["PreToolUse"]
    assert (matcher.matcher, matcher.on_failure) == (None, "block")  # for every tool
    (guard,) = matcher.hooks
    assert isinstance(guard, ReadGuard)
    assert guard.check("Read", {"file_path": "a.md"}) == {
        "file_path": str(tmp_path.resolve() / "a.md")
    }


def test_calls_after_the_first_are_announced_and_can_be_refused(
    tmp_path: Path, fake: FakeSdk
) -> None:
    started = sdk.StreamEvent("u", "s", {"type": "message_start"})
    left = [None, None]

    async def before_call(started: bool) -> None:
        assert started  # no tool was announced here
        if not left:
            raise CapReached("no calls left")
        left.pop()

    fake.answers = [[started, started, started, *ANSWER], [started, started, *ANSWER]]
    with pytest.raises(CapReached, match="no calls left"):
        ask(tmp_path, "What?", "Sure?", read_folder=tmp_path, before_call=before_call)
    ends = [line for line in events(tmp_path) if line["event"] == "model.call.end"]
    assert [line.get("error") for line in ends] == [None, "CapReached"]
    assert "interrupt" in fake.calls  # it must not go on by itself


@pytest.mark.parametrize("schema", [{"type": "object"}, {}])
def test_structured_output_streams_no_text(
    tmp_path: Path, fake: FakeSdk, schema: dict[str, Any]
) -> None:
    piece = delta(type="input_json_delta", partial_json="{")
    fake.answers = [[text("Here:"), piece, result(structured_output={"grade": "met"})]]
    assert ask(tmp_path, "Grade it", schema=schema) == [[Reply(data={"grade": "met"})]]
    assert fake.options.output_format == {"type": "json_schema", "schema": schema}


def test_missing_structured_output_is_an_error(tmp_path: Path, fake: FakeSdk) -> None:
    gave_up = result(subtype="error_max_structured_output_retries", is_error=True)
    for ending, message in ((result(), "in the form"), (gave_up, "structured_output_retries")):
        fake.answers = [[ending]]
        ending.usage = {"output_tokens": 7}
        with pytest.raises(UnusableAnswer, match=message) as error:
            ask(tmp_path, "Grade it", schema={"type": "object"})
        assert error.value.usage["output_tokens"] == 7


def test_an_unusable_answer_says_what_was_looked_up_and_the_session_goes_on(
    tmp_path: Path, fake: FakeSdk, monkeypatch: pytest.MonkeyPatch
) -> None:
    gave_up = result(subtype="error_max_structured_output_retries", is_error=True)
    fake.answers = [[gave_up], [result()], [result(structured_output={"answer": "Yes"})]]
    monkeypatch.setattr(ReadGuard, "lookups", property(lambda _: 2, lambda *_: None), raising=False)
    replies: list[Reply] = []
    retries: list[int] = []

    class Form(BaseModel):
        answer: str

    async def run() -> str:
        client = AgentSdkClient(load_model_config(tmp_path))
        async with client.open_session("interviewer", "", {}, tmp_path) as session:
            given, _ = await ask_usable(
                session, "What?", Form, lambda _: None, "answer", retries.append, replies.append
            )
        return given.answer

    assert asyncio.run(run()) == "Yes"
    assert ([reply.lookups for reply in replies], retries) == ([2, 2, 2], [1, 2])


@pytest.mark.parametrize("error", [ModelError("no connection"), CapReached("no calls left")])
def test_other_errors_are_not_asked_again(error: Exception) -> None:
    prompts: list[str] = []

    class Session:
        async def send(self, prompt: str) -> AsyncIterator[str | Reply]:
            prompts.append(prompt)
            raise error
            yield ""

        async def interrupt(self) -> None: ...

    class Form(BaseModel):
        answer: str

    with pytest.raises(type(error), match=str(error)):
        asyncio.run(ask_usable(Session(), "What?", Form, lambda _: None, "answer", lambda _: None))
    assert prompts == ["What?"]


def test_interrupt_ends_the_answer_and_the_session_goes_on(tmp_path: Path, fake: FakeSdk) -> None:
    stopped = result(subtype="error_during_execution", is_error=True)
    # " more" had already arrived when the interrupt was sent: it may not come out any more.
    fake.answers = [[text("One"), text(" more"), stopped], [text("Two"), result()]]
    setup_logging(Settings(tmp_path / "ai-interviewer-data", "ERROR", "INFO"))

    async def run() -> list[Any]:
        client = AgentSdkClient(load_model_config(tmp_path))
        items: list[Any] = []
        async with client.open_session("interviewer", "") as session:
            await session.interrupt()  # idle: does nothing
            async for item in session.send("a"):
                items.append(item)
                if item == "One":
                    await session.interrupt()
            items += [item async for item in session.send("b")]
        return items

    assert asyncio.run(run()) == ["One", Reply("One", interrupted=True), "Two", Reply("Two")]
    assert fake.calls == ["query a", "interrupt", "query b", "disconnect"]
    log = events(tmp_path)
    assert all(line["level"] == "INFO" for line in log)
    stops = [i for i, line in enumerate(log) if line["event"] == "model.call.interrupted"]
    assert len(stops) == 1 and log[stops[0]]["seconds"] >= 0
    assert log[stops[0]]["result"] == "error_during_execution"
    assert (log[stops[0] + 1]["event"], log[stops[0] + 1]["interrupted"]) == (
        "model.call.end",
        True,
    )


@pytest.mark.parametrize("rest", [[text(" more"), result()], [result()], [], [Exception("gone")]])
def test_closed_session_gives_nothing_more(tmp_path: Path, fake: FakeSdk, rest: list[Any]) -> None:
    fake.answers = [[text("One"), *rest]]

    async def run() -> None:
        client = AgentSdkClient(load_model_config(tmp_path))
        async with client.open_session("interviewer", "") as session:
            stream = session.send("a")
            assert await anext(stream) == "One"
        with pytest.raises(RuntimeError, match="the session is closed"):
            await anext(stream)
        with pytest.raises(RuntimeError, match="the session is closed"):
            await anext(session.send("b"))
        await session.interrupt()

    asyncio.run(run())
    assert fake.calls == ["query a", "disconnect"]


def test_second_prompt_during_an_answer_is_refused(tmp_path: Path, fake: FakeSdk) -> None:
    fake.answers = [ANSWER]

    async def run() -> None:
        client = AgentSdkClient(load_model_config(tmp_path))
        async with client.open_session("interviewer", "") as session:
            await anext(session.send("a"))
            await anext(session.send("b"))

    with pytest.raises(RuntimeError, match="not read to its end"):
        asyncio.run(run())


@pytest.mark.parametrize(
    ("answer", "message", "logged"),
    [
        (
            [
                sdk.AssistantMessage([], "<synthetic>", error="rate_limit"),
                result(is_error=True, result="Limit reached", api_error_status=429),
            ],
            "Claude did not answer: Limit reached",
            "rate_limit",
        ),
        (
            [result(subtype="error_max_turns", is_error=True, errors=["too many"])],
            "Claude did not answer: too many",
            "error_max_turns",
        ),
        ([text("Half"), sdk.ProcessError("gone")], "Claude Code stopped working", "ProcessError"),
        ([text("Half")], "ended before the answer was complete", "no_result"),
    ],
)
def test_failed_call_is_an_error_and_logged(
    tmp_path: Path, fake: FakeSdk, answer: list[Any], message: str, logged: str
) -> None:
    fake.answers = [answer]
    with pytest.raises(ModelError, match=message):
        ask(tmp_path, "What?")
    end, closed = events(tmp_path)[-2:]
    assert closed["event"] == "model.session.close"
    assert (end["event"], end["level"], end["error"]) == ("model.call.end", "ERROR", logged)
    assert fake.calls[-1] == "disconnect"


def test_claude_code_that_does_not_start_is_an_error(tmp_path: Path, fake: FakeSdk) -> None:
    fake.connect_error = Exception("Control request timeout: initialize")
    with pytest.raises(ModelError, match="cannot start Claude Code: Control request timeout"):
        ask(tmp_path, "What?")
    assert events(tmp_path)[-1]["event"] == "model.connect.failed"


def test_failed_sign_in_check_is_an_error(tmp_path: Path, fake: FakeSdk) -> None:
    fake.info_error = sdk.CLIConnectionError("Not connected")
    with pytest.raises(ModelError, match="cannot start Claude Code: Not connected"):
        ask(tmp_path, "What?")
    assert fake.calls == ["disconnect"]


@pytest.mark.parametrize("variable", ADDRESS_VARIABLES)
def test_gateway_is_refused_before_claude_code_starts(
    tmp_path: Path, fake: FakeSdk, monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    monkeypatch.setenv(variable, "https://user:secret@gateway.example")
    with pytest.raises(ModelError, match=f"{variable} is set"):
        ask(tmp_path, "What?")
    assert fake.calls == []
    assert "gateway.example" not in json.dumps(events(tmp_path))


# What Claude Code 2.1.358 reports for each kind of sign-in.
@pytest.mark.parametrize(
    ("account", "problem"),
    [
        ({"apiProvider": "firstParty", "tokenSource": "none"}, "not signed in"),
        ({"apiProvider": "firstParty"}, "not signed in"),  # a Claude Console profile
        ({**PLAN, "apiKeySource": "ANTHROPIC_API_KEY"}, "an API key .ANTHROPIC_API_KEY"),
        (
            {"apiProvider": "firstParty", "tokenSource": "ANTHROPIC_AUTH_TOKEN"},
            "would use ANTHROPIC_AUTH_TOKEN",
        ),
        # Not seen from Claude Code, but a plan may never hide another credential.
        ({**PLAN, "tokenSource": "ANTHROPIC_AUTH_TOKEN"}, "would use ANTHROPIC_AUTH_TOKEN"),
        ({**PLAN, "tokenSource": "none"}, "not signed in"),
        ({"apiProvider": "bedrock"}, "set up to use bedrock"),
        ({}, "an unknown provider"),
    ],
)
def test_anything_but_a_plan_is_refused_before_a_prompt(
    tmp_path: Path, fake: FakeSdk, account: dict[str, Any], problem: str
) -> None:
    fake.account = account
    with pytest.raises(ModelError, match=problem):
        ask(tmp_path, "What?")
    assert fake.calls == ["disconnect"]
    assert events(tmp_path)[-1]["event"] == "model.sign_in.refused"


def test_plan_token_is_accepted(tmp_path: Path, fake: FakeSdk) -> None:
    fake.account = {"apiProvider": "firstParty", "tokenSource": "CLAUDE_CODE_OAUTH_TOKEN"}
    fake.answers = [ANSWER]
    assert len(ask(tmp_path, "What?")) == 1


def test_ask_prints_the_answer(
    tmp_path: Path, fake: FakeSdk, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.answers = [ANSWER]
    assert main(["ask", "What is a hash map?"]) == 0
    assert capsys.readouterr().out == "A hash map maps.\n"
    assert [line["event"] for line in events(tmp_path)] == [
        "model.config.loaded",
        "model.session.open",
        "model.cap.count",
        "model.call.start",
        "model.call.first_token",
        "model.call.end",
        "model.session.close",
    ]


def test_ask_stops_at_a_cap(
    tmp_path: Path, fake: FakeSdk, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "models.toml").write_text("[caps.day]\nall = 1\n", "utf-8")
    fake.answers = [ANSWER]
    assert main(["ask", "One?"]) == 0
    assert main(["ask", "Two?"]) == 1
    assert "the cap of 1 per day for all models together is reached" in capsys.readouterr().err
    assert "query Two?" not in fake.calls


def test_ask_prints_an_error_on_its_own_line(
    fake: FakeSdk, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.answers = [[text("Half"), result(is_error=True, result="Overloaded")]]
    assert main(["ask", "What?"]) == 1
    output = capsys.readouterr()
    assert output.out == "Half\n"
    assert output.err.endswith("interviewer: Claude did not answer: Overloaded\n")


def test_ask_refuses_an_empty_question(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["ask", " "])
    assert "the question is empty" in capsys.readouterr().err


def test_ctrl_c_stops_quietly(fake: FakeSdk, monkeypatch: pytest.MonkeyPatch) -> None:
    async def stop(client: object, prompt: str) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr("interviewer.cli._ask", stop)
    assert main(["ask", "What?"]) == 130
