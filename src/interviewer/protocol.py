"""The messages between the app's page and the server, as JSON over one WebSocket.

``web/protocol.ts`` holds the same messages for the page: change both together.
"""

import base64
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EncodedBytes, EncoderProtocol, Field, TypeAdapter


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


class Typing(_Message):
    """From the page, every few seconds while there is an answer that is not sent yet."""

    type: Literal["typing"] = "typing"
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


class Interrupt(_Message):
    """From the page: stop the interviewer. From the server: play no more of the sound sent."""

    type: Literal["interrupt"] = "interrupt"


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
    Start | Answer | Typing | Retry | Finish | Audio | Interrupt, Field(discriminator="type")
]
ServerMessage = Hello | State | Text | End | Audio | Interrupt | Note | Error

client_message: TypeAdapter[ClientMessage] = TypeAdapter(ClientMessage)
