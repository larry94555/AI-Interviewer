"""The messages between the app's page and the server, as JSON over one WebSocket.

``web/protocol.ts`` holds the same messages for the page: change both together.
"""

from typing import Annotated, Literal

from pydantic import Base64Bytes, BaseModel, ConfigDict, Field, TypeAdapter


class _Message(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Hello(_Message):
    """The first message of the server, once the page is connected."""

    type: Literal["hello"] = "hello"
    version: str


class Text(_Message):
    """From the page: a typed answer. From the server: the next piece of what it says."""

    type: Literal["text"] = "text"
    text: str


class Audio(_Message):
    """A piece of sound, of the microphone or of the interviewer's voice."""

    type: Literal["audio"] = "audio"
    rate: Annotated[int, Field(gt=0)]  # samples per second
    pcm: Base64Bytes  # 16 bit samples of one channel, little endian


class Interrupt(_Message):
    """From the page: stop the interviewer. From the server: play no more of the sound sent."""

    type: Literal["interrupt"] = "interrupt"


class Error(_Message):
    """Something the server could not do. The message is written for the user."""

    type: Literal["error"] = "error"
    message: str


ClientMessage = Annotated[Text | Audio | Interrupt, Field(discriminator="type")]
ServerMessage = Hello | Text | Audio | Interrupt | Error

client_message: TypeAdapter[ClientMessage] = TypeAdapter(ClientMessage)
