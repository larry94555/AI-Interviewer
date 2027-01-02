"""The interviewer's voice: what Claude says is spoken, sentence by sentence, while it still writes.

``load_voice`` loads Kokoro, which turns one sentence into sound on this computer. ``Speaking``
follows the messages of the interview that go to the page, and sends the sound of them after them.

Whatever fails here only switches the voice off: the text is always there.
"""

import asyncio
import base64
import hashlib
import logging
import re
import time
import urllib.request
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path

import numpy

from interviewer.full_speed import set_full_speed
from interviewer.jobs import Once
from interviewer.logs import log_event
from interviewer.protocol import (
    Audio,
    End,
    Error,
    Interrupt,
    ServerMessage,
    Speech,
    State,
    Text,
    Voice,
)

VOICE = "af_heart"
URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/"
MODEL, VOICES = "kokoro-v1.0.onnx", "voices-v1.0.bin"
FILES = {  # with their SHA-256, because a download can be cut off or changed
    MODEL: "beb0d1848dee9a49da392cc3df26958d46cfa35d321edf434f52949153f0df3a",
    VOICES: "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}
DOWNLOAD_SECONDS = 30  # without any data, after which a download has failed
PAUSE = 0.25  # seconds of silence after a sentence: Kokoro leaves none

# The end of a sentence, once the next one begins. A small letter after it means that it was none,
# such as in "save() etc. and". A new line ends one too.
_END = re.compile(r"(?<!\be\.g)(?<!\bi\.e)[.!?][\"')\]]*\s+(?=[^\sa-z])|\n+")

# A sentence to its sound: 16-bit samples of one channel, and how many there are in a second.
Speak = Callable[[str], tuple[bytes, int]]


class VoiceError(Exception):
    """There is no voice. The message is written for the user."""


def download_voice(folder: Path) -> bool:
    """Get the files of Kokoro that are not there yet. Whether there were any."""
    missing = [name for name in FILES if not (folder / name).exists()]
    for name in missing:
        part = folder / f"{name}.part"
        digest = hashlib.sha256()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            with (
                urllib.request.urlopen(URL + name, timeout=DOWNLOAD_SECONDS) as response,
                part.open("wb") as file,
            ):
                while block := response.read(1 << 20):
                    file.write(block)
                    digest.update(block)
            if digest.hexdigest() != FILES[name]:
                raise VoiceError(f"the download of {URL + name} is not complete, or not the file")
            part.replace(folder / name)
        except (OSError, HTTPException) as error:
            raise VoiceError(f"cannot download {URL + name}: {error}") from error
    return bool(missing)


def load_voice(folder: Path) -> Speak:
    """Load Kokoro, and use it once so that the first sentence is not slower than the others.

    ``folder``: where its files are. The first time on a computer they are downloaded.
    """
    from kokoro_onnx import Kokoro  # takes a second, and most commands do not need it

    start = time.perf_counter()
    try:
        set_full_speed(True)
    except OSError as error:  # it still speaks, only slower
        log_event(logging.WARNING, "tts.full_speed_refused", error=str(error))
    downloaded = download_voice(folder)
    # It warns on the console of each name from code, which it speaks all the same.
    logging.getLogger("phonemizer").setLevel(logging.ERROR)
    kokoro = Kokoro(str(folder / MODEL), str(folder / VOICES))

    def speak(sentence: str) -> tuple[bytes, int]:
        sound, rate = kokoro.create(sentence, voice=VOICE)
        samples = (numpy.clip(sound, -1, 1) * 32767).astype("<i2")
        return samples.tobytes() + bytes(2 * int(PAUSE * rate)), rate

    speak("Ready.")
    seconds = round(time.perf_counter() - start, 3)
    log_event(logging.INFO, "tts.load", voice=VOICE, download=downloaded, seconds=seconds)
    return speak


class Sentences:
    """Cuts a text into sentences while it is still being written."""

    def __init__(self) -> None:
        self._text = ""  # since the last whole sentence

    def feed(self, piece: str) -> list[str]:
        """The sentences that are complete with this piece. Together they are the whole text."""
        self._text += piece
        done, begin = [], 0
        for end in _END.finditer(self._text):
            done.append(self._text[begin : end.end()])
            begin = end.end()
        self._text = self._text[begin:]
        return done

    def rest(self) -> list[str]:
        """The last sentence, now that the text is complete."""
        last, self._text = self._text, ""
        return [last] if last else []


def to_speak(sentence: str) -> str:
    """Without signs that would be read out or have no sound. Empty if nothing else is in it."""
    cleaned = re.sub(r"[*`]", "", sentence).strip()
    return cleaned if re.search(r"\w", cleaned) else ""


@dataclass(frozen=True)
class _Sentence:
    text: str  # empty after the last one
    number: int  # in what Claude says at once
    began: float  # when the first of that text came
    turn: int  # of ``Speaking``
    begin: int = 0  # in the whole text
    end: int = 0


class Speaking:
    """The voice on one page. ``follow`` gets what the page got, and ``run`` does the slow work."""

    def __init__(
        self, voice: Once[Speak], send: Callable[[ServerMessage], Awaitable[None]]
    ) -> None:
        self._voice = voice
        self._send = send
        self._on = False  # wanted by the user
        # Raised each time it is switched on or off. What was begun before that, also a loading
        # that fails only now, says nothing about the voice that the user wants since then.
        self._wish = 0
        # What to say, one after the other, each with its wish. None: only get ready.
        self._queue: asyncio.Queue[tuple[int, _Sentence | None]] = asyncio.Queue()
        self._turn = 0  # ``stop`` raises it: what belongs to an earlier one is not said any more
        self._speaking = False  # the page was told so in this turn
        self._sentences = Sentences()
        self._complete = True  # the text that Claude is writing
        self._muted = False  # the rest of it, because the user broke in
        self._text = ""  # all of it so far
        self._cut = 0  # how much of it is cut into sentences
        self._sent: list[tuple[_Sentence, float]] = []  # of it, with the seconds of their sound
        self._number = 0
        self._began = 0.0

    async def switch(self, on: bool) -> None:
        if on != self._on:
            self._on = on
            self._wish += 1
            if on:
                self._queue.put_nowait((self._wish, None))
        if not on:
            await self.stop()

    @property
    def on(self) -> bool:
        return self._on

    @property
    def all_sent(self) -> bool:
        """All the sound of the last text was sent, and nothing has stopped it."""
        return self._speaking and self._complete and len(self._sent) == self._number

    async def repeat(self, text: str) -> None:
        """Say a complete text once more, which the page shows already."""
        await self.stop()
        await self.follow(Text(text=text))
        await self.follow(End())

    async def follow(self, message: ServerMessage) -> None:
        """A message of the interview, after the page got it."""
        if isinstance(message, Text):
            if self._complete:
                self._complete, self._number, self._began = False, 0, time.perf_counter()
                self._muted, self._text, self._cut, self._sent = False, "", 0, []
            self._text += message.text
            await self._say(self._sentences.feed(message.text))
        elif isinstance(message, End):
            self._complete = True
            await self._say(self._sentences.rest())
            if self._number:
                self._put("")
        elif isinstance(message, State) and (
            # The last words of an interview are still said after its end.
            message.state == "busy" or (message.state == "idle" and not self._complete)
        ):
            await self.stop()

    async def _say(self, sentences: list[str]) -> None:
        for sentence in sentences:
            begin, self._cut = self._cut, self._cut + len(sentence)
            text = to_speak(sentence)
            if not text or not self._on or self._muted:
                continue
            self._number += 1
            self._put(text, begin)
            if self._number == 1:  # before the page can hear that the user may answer
                self._speaking = True
                await self._send(Speech(on=True))

    def _put(self, sentence: str, begin: int = 0) -> None:
        made = _Sentence(sentence, self._number, self._began, self._turn, begin, self._cut)
        self._queue.put_nowait((self._wish, made))

    async def stop(self) -> None:
        """Say nothing more of what came until now."""
        self._forget()
        await self._silence()

    def _forget(self) -> None:
        self._turn += 1
        self._sentences = Sentences()
        self._complete = True

    async def _silence(self) -> None:
        if self._speaking:
            self._speaking = False
            await self._send(Interrupt())

    async def barge_in(self, played: float) -> int | None:
        """The user broke in when this many seconds of the text were heard.

        Says nothing more of it, also of what Claude still writes. Gives how many characters of it
        were spoken, in whole words: an estimate, from how long its sentence took. None if that
        text is over already.
        """
        if not self._speaking:
            return None
        complete, spoken = self._complete, self._spoken(played)
        self._forget()
        # Before anything is sent: more of the text can come meanwhile.
        self._complete, self._muted, self._number = complete, True, 0
        await self._silence()
        return spoken

    def _spoken(self, played: float) -> int:
        spoken = 0
        for sentence, seconds in self._sent:
            speech = max(seconds - PAUSE, 0)
            if played < speech:
                length = sentence.end - sentence.begin
                spoken = sentence.begin + int(length * played / speech)
                while spoken > sentence.begin and not self._text[spoken].isspace():
                    spoken -= 1
                break
            played -= seconds
            spoken = sentence.end
            if played <= 0:
                break
        return spoken

    async def run(self) -> None:
        """Until it is cancelled, or ``send`` raises because the page is gone."""
        while True:
            wish, sentence = await self._queue.get()
            if wish != self._wish or (sentence and sentence.turn != self._turn):
                continue
            if sentence and not sentence.text:
                await self._send(Speech(on=False))
                continue
            try:
                speak = await self._voice.get()
                made = await self._make(speak, sentence) if sentence else None
            except Exception as error:
                await self._fail(error, wish)
                continue
            if wish != self._wish:
                continue
            if made and sentence and sentence.turn == self._turn:
                if sentence.began == self._began:  # else another text has begun already
                    self._sent.append((sentence, len(made.pcm) / 2 / made.rate))
                await self._send(made)
                if sentence.number == 1:
                    seconds = round(time.perf_counter() - sentence.began, 3)
                    # Not complete: Claude was still writing when the voice began.
                    log_event(
                        logging.INFO, "tts.first_audio", seconds=seconds, complete=self._complete
                    )
            elif not sentence:
                await self._send(Voice(on=True))

    async def _make(self, speak: Speak, sentence: _Sentence) -> Audio:
        start = time.perf_counter()
        log_event(
            logging.INFO, "tts.sentence.start", number=sentence.number, chars=len(sentence.text)
        )
        pcm, rate = await asyncio.to_thread(speak, sentence.text)
        log_event(
            logging.INFO,
            "tts.sentence.end",
            number=sentence.number,
            seconds=round(time.perf_counter() - start, 3),
            audio_seconds=round(len(pcm) / 2 / rate, 1),
        )
        return Audio(rate=rate, pcm=base64.b64encode(pcm))

    async def _fail(self, error: Exception, wish: int) -> None:
        # Only the kind of an unknown one: Kokoro's own messages can have the sentence in them.
        log_event(logging.ERROR, "tts.failed", error=type(error).__name__)
        if wish != self._wish:
            return
        why = str(error) if isinstance(error, VoiceError) else "Kokoro failed. The log says more"
        await self.switch(False)
        await self._send(Error(message=f"The voice is off: {why}"))
        await self._send(Voice(on=False))
