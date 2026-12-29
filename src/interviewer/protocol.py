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
    """From the page: a typed answer. From the server: the next piece of what it says."""

    type: Literal["text"] = "text"
    text: str


class End(_Message):
    """From the server: the answer is complete. An answer that fails ends with ``Error``."""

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


class Error(_Message):
    """Something the server could not do. The message is written for the user."""

    type: Literal["error"] = "error"
    message: str


ClientMessage = Annotated[Text | Audio | Interrupt, Field(discriminator="type")]
ServerMessage = Hello | Text | End | Audio | Interrupt | Error

client_message: TypeAdapter[ClientMessage] = TypeAdapter(ClientMessage)
