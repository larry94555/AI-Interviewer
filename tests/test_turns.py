"""When a spoken answer begins and ends: with made up chances of speech, and with the real Silero
VAD, which is a part of the packages and needs no download."""

from pathlib import Path
from typing import Any

import pytest

from interviewer import speech
from interviewer.cli import main
from interviewer.speech import SECOND, Heard, Recognizer
from interviewer.turns import FRAME_BYTES, FRAME_SECONDS, SpokenTurn, load_vad

FIXTURES = Path(__file__).parent / "fixtures"
PAUSE = 2.5


@pytest.fixture
def events(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level("INFO", logger="interviewer")
    return caplog


def log_fields(caplog: pytest.LogCaptureFixture, event: str) -> list[dict[str, Any]]:
    return [r.__dict__["fields"] for r in caplog.records if r.getMessage() == event]


def frames(value: int, seconds: float) -> bytes:
    """Each byte is the chance of speech in percent."""
    return bytes([value]) * FRAME_BYTES * round(seconds / FRAME_SECONDS)


def made_up(pause: float = PAUSE) -> SpokenTurn:
    return SpokenTurn(lambda frame: frame[0] / 100, pause)


def test_a_pause_to_think_does_not_end_the_turn_and_a_longer_silence_does(
    events: pytest.LogCaptureFixture,
) -> None:
    turn = made_up()
    assert turn.feed(frames(0, 10)) == b"" and not turn.began  # it waits for the first word
    turn.feed(frames(90, 1) + frames(0, 2) + frames(90, 1))
    assert turn.began and not turn.over
    turn.feed(frames(0, 2.4))
    assert not turn.over
    turn.feed(frames(0, 0.2))
    assert turn.over
    assert turn.end() == b""
    assert len(log_fields(events, "vad.speech_start")) == 1
    (end,) = log_fields(events, "vad.turn_end")
    assert end == {"reason": "silence", "seconds": 6.5, "silence": 2.5, "longest_pause": 2.0}


def test_only_speech_and_the_edges_of_the_silence_are_heard() -> None:
    turn = made_up()
    first, second = frames(90, 1), frames(80, 1)
    heard = turn.feed(frames(1, 5) + first + frames(2, 2) + second + frames(3, 3))
    # 6 frames before speech and 9 after it.
    assert heard == b"".join(
        [b"\1" * 6 * FRAME_BYTES, first, b"\2" * 15 * FRAME_BYTES, second, b"\3" * 9 * FRAME_BYTES]
    )


def test_a_short_silence_is_heard_as_it_was() -> None:
    sound = frames(90, 1) + frames(2, 0.45) + frames(90, 1)
    assert made_up().feed(sound) == sound


def test_the_pieces_may_have_any_size() -> None:
    sound = frames(0, 1) + frames(90, 1) + frames(0, 1) + frames(90, 1) + frames(0, 3)
    turn = made_up()
    heard = b"".join(turn.feed(sound[at : at + 700]) for at in range(0, len(sound), 700))
    assert turn.over and heard == made_up().feed(sound)


def answers(sound: bytes, size: int) -> list[bytes]:
    """What is heard of each turn, if the sound comes in pieces of this many bytes."""
    turn, heard = made_up(), [b""]
    for at in range(0, len(sound), size):
        heard[-1] += turn.feed(sound[at : at + size])
        while turn.over:
            rest, turn = turn.rest, made_up()
            heard.append(turn.feed(rest))
    return heard


def test_speech_right_after_the_end_of_a_turn_belongs_to_the_next_one() -> None:
    turn = made_up()
    turn.feed(frames(90, 1) + frames(0, 2.4))
    turn.feed(frames(0, 0.2) + frames(80, 1) + b"\x50" * 10)  # the end and new speech in one piece
    assert turn.over and turn.rest.endswith(frames(80, 1) + b"\x50" * 10)
    following = made_up()
    assert following.feed(turn.rest).endswith(frames(80, 1)) and following.began


def test_the_size_of_the_pieces_does_not_change_the_turns() -> None:
    sound = (frames(90, 1) + frames(0, 2.6) + frames(80, 0.1) + frames(0, 2.6)) * 2
    by_frame = answers(sound, FRAME_BYTES)
    assert len(by_frame) == 5 and all(by_frame[:4])  # four answers, and then nothing more
    for size in (700, SECOND // 10, 3 * SECOND, len(sound)):
        assert answers(sound, size) == by_frame


def test_speech_needs_a_clear_beginning_and_may_get_softer() -> None:
    turn = made_up()
    turn.feed(frames(45, 3))
    assert not turn.began
    turn.feed(frames(50, 0.1) + frames(35, 5))
    assert turn.began and not turn.over
    turn.feed(frames(34, 0.1) + frames(45, PAUSE))  # after a silence it must be clear again
    assert turn.over


def test_speech_over_the_voice_must_be_clearer_and_loses_no_beginning() -> None:
    turn = made_up()
    turn.over_voice(True)
    turn.feed(frames(65, 2) + frames(95, 3 * FRAME_SECONDS) + frames(0, 1))  # an echo and a click
    assert not turn.began
    soft, clear = frames(40, 0.5), frames(70, 4 * FRAME_SECONDS)
    heard = turn.feed(soft + clear)
    assert turn.began and heard == frames(0, 6 * FRAME_SECONDS) + soft + clear
    assert turn.noticed_after == round(20 * FRAME_SECONDS, 3)
    turn.feed(frames(0, 1) + frames(65, PAUSE))  # an echo does not keep the turn open
    assert turn.over

    after = made_up()
    after.over_voice(True)
    after.feed(frames(60, 1))
    after.over_voice(False)
    after.feed(frames(60, FRAME_SECONDS))
    assert after.began


def test_the_end_key_ends_the_turn_at_once(events: pytest.LogCaptureFixture) -> None:
    turn = made_up()
    assert turn.end() == b"" and not turn.over  # there is no answer yet
    turn.feed(frames(90, 1) + b"\x5a" * 100)
    turn.hold(True)
    assert turn.end() == b"\x5a" * 100 and turn.over  # the last sound is not lost
    (end,) = log_fields(events, "vad.turn_end")
    assert end["reason"] == "key" and end["silence"] == 0


def test_a_held_turn_goes_on_and_the_wait_starts_anew_after_it() -> None:
    turn = made_up()
    turn.feed(frames(90, 1) + frames(0, 2))
    turn.hold(True)
    turn.feed(frames(0, 60))
    turn.hold(False)
    turn.feed(frames(0, 2.4))
    assert not turn.over
    turn.feed(frames(0, 0.2))
    assert turn.over


def test_silero_keeps_a_two_second_pause_in_one_turn() -> None:
    fresh = load_vad()
    sound = speech.read_recording(FIXTURES / "thinking_pause.wav")
    patient, hasty = SpokenTurn(fresh(), PAUSE), SpokenTurn(fresh(), 0.7)
    patient.feed(sound)
    assert patient.began and not patient.over
    assert 2.0 <= patient._longest < PAUSE
    patient.feed(bytes(3 * SECOND))
    assert patient.over
    hasty.feed(sound)
    assert hasty.over


def test_silero_hears_no_speech_in_silence_and_noise() -> None:
    import numpy

    noise = numpy.random.default_rng(1).normal(0, 1000, 5 * speech.SAMPLE_RATE).astype("<i2")
    turn = SpokenTurn(load_vad()(), PAUSE)
    turn.feed(bytes(5 * SECOND) + noise.tobytes())
    assert not turn.began


@pytest.fixture
def at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """The recording takes no time, and a fake Whisper tells tenths of a second."""

    async def as_spoken(sound: bytes) -> Any:
        for at in range(0, len(sound), SECOND // 10):
            yield sound[at : at + SECOND // 10]

    def hear(sound: bytes, terms: str) -> Heard:
        return Heard(str(round(10 * len(sound) / SECOND)), complete=True)

    monkeypatch.setattr("interviewer.cli.as_spoken", as_spoken)
    monkeypatch.setattr("interviewer.cli.load_speech", lambda: Recognizer(hear))


@pytest.mark.parametrize(
    ("options", "reasons"),
    [
        ([], ["silence"]),
        (["--pause-ms", "700"], ["silence", "silence"]),
        (["--pause-ms", "700", "--hold", "3", "6"], ["silence"]),
        (["--end-at", "2"], ["key", "silence"]),
        (["--hold", "0", "20", "--end-at", "2"], ["key", "silence"]),
    ],
)
def test_the_command_shows_each_answer(
    at_once: None,
    options: list[str],
    reasons: list[str],
    events: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["transcribe", str(FIXTURES / "thinking_pause.wav"), *options]) == 0
    out = capsys.readouterr().out
    assert [entry["reason"] for entry in log_fields(events, "vad.turn_end")] == reasons
    assert out.count("Final text") == len(reasons) and f"Answer {len(reasons)} is over" in out


def test_the_command_tells_when_nobody_spoke(
    at_once: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("interviewer.cli.read_recording", lambda file: bytes(SECOND))
    assert main(["transcribe", "a.wav"]) == 0
    assert capsys.readouterr().out.endswith("No speech was found in the recording.\n")


def test_the_command_loses_no_speech_between_two_answers(
    at_once: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The first answer ends after 11264 bytes, in the middle of the piece of 0.1 s that ends at
    # 12800, and all of the second answer is in the rest of that piece.
    sound = b"\1" * FRAME_BYTES + bytes(10 * FRAME_BYTES) + b"\1" * FRAME_BYTES
    monkeypatch.setattr("interviewer.cli.read_recording", lambda file: sound)
    monkeypatch.setattr("interviewer.cli.load_vad", lambda: lambda: lambda frame: float(any(frame)))
    assert main(["transcribe", "a.wav", "--pause-ms", "300"]) == 0
    assert "Answer 2 is over" in capsys.readouterr().out


@pytest.mark.parametrize("wrong", ["-1", "inf", "nan", "soon"])
def test_seconds_must_be_a_number(wrong: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["transcribe", "a.wav", f"--end-at={wrong}"])
    assert "must be a number of seconds" in capsys.readouterr().err


def test_the_user_may_be_done_before_the_turn_is_over() -> None:
    for pause, maybe in ((2.5, 1.0), (0.8, 0.4)):
        turn = made_up(pause)
        turn.feed(frames(0, 5))
        assert not turn.paused  # nothing was said
        for _ in range(2):
            turn.feed(frames(90, 1) + frames(0, maybe - 0.1))
            assert not turn.paused
            turn.feed(frames(0, 0.2))
            assert turn.paused
        turn.hold(True)
        turn.feed(frames(0, 5))
        assert not turn.paused
        turn.hold(False)
        turn.feed(frames(0, 5))
        assert turn.over and not turn.paused
