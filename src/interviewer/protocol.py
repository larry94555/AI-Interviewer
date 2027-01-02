"""The messages between the app's page and the server, as JSON over one WebSocket.

``web/protocol.ts`` holds the same messages for the page: change both together.
"""

import base64
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EncodedBytes, EncoderProtocol, Field, TypeAdapter

from interviewer.controls import Control


class _Message(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class _Samples(EncoderProtocol):
    """16 bit samples as base64. Pydantic's own base64 type skips characters that are not base64."""

    @classmethod
    def decode(cls, data: bytes) -> bytes:
        samples = base64.b64decode(data, validate=True)
        if len(samples) % 2:
            raise ValueError("half a sample")
        return samples

    @classmethod
    def encode(cls, value: bytes) -> bytes:
        return base64.b64encode(value)


class Hello(_Message):
    """The first message of the server, once the page is connected."""

    type: Literal["hello"] = "hello"
    version: str


class Text(_Message):
    """From the server: the next piece of what the interviewer says."""

    type: Literal["text"] = "text"
    text: str


class Start(_Message):
    """From the page: interview the user about this content, the name of a workspace."""

    type: Literal["start"] = "start"
    content: str


class Answer(_Message):
    """From the page: the user's answer."""

    type: Literal["answer"] = "answer"
    text: str
    question: int  # of the ``State`` that it answers: a late one must not answer the next question


class Prepare(_Message):
    """From the page: what the user has said is the answer, unless they go on or change it."""

    type: Literal["prepare"] = "prepare"
    text: str  # as it would be in ``Answer``
    question: int  # as in ``Answer``


class Typing(_Message):
    """From the page, every few seconds while there is an answer that is not sent yet."""

    type: Literal["typing"] = "typing"
    question: int  # as in ``Answer``


class Playing(_Message):
    """From the page, every few seconds until the voice has said all (``Speech``), and then once
    more: the user needs no time to think before that."""

    type: Literal["playing"] = "playing"
    question: int  # as in ``Answer``


class Retry(_Message):
    """From the page: try again what failed (``State`` "failed")."""

    type: Literal["retry"] = "retry"


class Finish(_Message):
    """From the page: end the interview now."""

    type: Literal["finish"] = "finish"


class State(_Message):
    """From the server: whose turn it is.

    ``idle``: there is no interview. ``busy``: Claude is thinking or speaking. A text that is
    not complete by then stays so. ``listening``: the user can answer. ``failed``: the
    interview waits for ``Retry`` or ``Finish``.
    """

    type: Literal["state"] = "state"
    state: Literal["idle", "busy", "listening", "failed"]
    # When ``listening``:
    question: int | None = None  # the number of its turn
    seconds_left: int | None = None  # of the interview, below 0 once the time is up
    grace_seconds: int | None = None  # after that, to finish the last answer


class End(_Message):
    """From the server: what the interviewer says is complete, and saved."""

    type: Literal["end"] = "end"


class Audio(_Message):
    """A piece of sound, of the microphone or of the interviewer's voice."""

    type: Literal["audio"] = "audio"
    rate: Annotated[int, Field(gt=0)]  # samples per second
    # Of one channel, little endian.
    pcm: Annotated[bytes, EncodedBytes(encoder=_Samples)]


class Microphone(_Message):
    """From the page: the user switched it on or off. From the server: it is on and heard from now
    on, or it is off although the user wanted it on. An ``Error`` before that says why."""

    type: Literal["microphone"] = "microphone"
    on: bool


class Voice(_Message):
    """From the page: the user wants to hear the interviewer, or not. From the server: the voice is
    ready, or it is off although the user wanted it. An ``Error`` before that says why."""

    type: Literal["voice"] = "voice"
    on: bool


class Speech(_Message):
    """From the server: the voice will say something, also if its sound takes a while, or all the
    sound of it is sent. ``Interrupt`` ends it too. From the page: the voice begins to be heard, or
    it is over."""

    type: Literal["speech"] = "speech"
    on: bool


class Hold(_Message):
    """From the page: while it is on, no silence ends the spoken answer."""

    type: Literal["hold"] = "hold"
    on: bool


class EndTurn(_Message):
    """From the page: the spoken answer is over now, without a silence."""

    type: Literal["end_turn"] = "end_turn"


class Heard(_Message):
    """From the server: what was said into the microphone. It is no answer until the page sends it.

    The first one of a turn comes when the user begins to speak, mostly without text. The last one
    is ``final``, and comes for every turn, in their order.
    """

    type: Literal["heard"] = "heard"
    turn: int  # the number of the spoken answer
    text: str  # all of the turn so far
    final: bool = False
    paused: bool = False  # not final, but the text has all that was said until now
    complete: bool = True  # False: some of the final text can be missing
    control: Control | None = None  # the final text is this control, and no answer


class SpokenControl(_Message):
    """From the page: the user said this control (``Heard``), and the page acts on it.

    For ``repeat``, the app says the question once more, and for ``wait`` no silence counts.
    For ``rephrase`` and ``skip``, what the user said follows as their ``Answer``.
    """

    type: Literal["control"] = "control"
    control: Control
    question: int  # as in ``Answer``


class Interrupt(_Message):
    """From the server: play no more of the sound sent."""

    type: Literal["interrupt"] = "interrupt"


class BargeIn(_Message):
    """From the page: the user began to speak or type while the voice spoke, so it is silent now."""

    type: Literal["barge_in"] = "barge_in"
    by: Literal["speech", "typing"]
    # Seconds of the sound that were heard, without the silence between two sentences.
    played: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    # Seconds until the loudspeaker is silent too, which the browser estimates.
    delay: Annotated[float, Field(ge=0, allow_inf_nan=False)]


class Note(_Message):
    """From the server: something that the app itself tells the user."""

    type: Literal["note"] = "note"
    message: str
    # The name of the folder of an interview that is over and saved: its report can follow.
    interview: str | None = None


class Error(_Message):
    """Something the server could not do. The message is written for the user."""

    type: Literal["error"] = "error"
    message: str


ClientMessage = Annotated[
    Start
    | Answer
    | Prepare
    | Typing
    | Playing
    | Retry
    | Finish
    | Microphone
    | Audio
    | Hold
    | EndTurn
    | Voice
    | Speech
    | SpokenControl
    | BargeIn,
    Field(discriminator="type"),
]
ServerMessage = (
    Hello
    | State
    | Text
    | End
    | Microphone
    | Heard
    | Voice
    | Speech
    | Audio
    | Interrupt
    | Note
    | Error
)

client_message: TypeAdapter[ClientMessage] = TypeAdapter(ClientMessage)
