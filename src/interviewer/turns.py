"""When a spoken answer begins and ends.

``load_vad`` loads Silero VAD, a small model that says how likely a short piece of sound is speech.
Each answer is a ``SpokenTurn``: ``feed`` takes the sound of the microphone and gives back the part
that is worth turning into text. The turn is over after a long enough silence, so that a pause to
think does not end it, or at once with ``end``. ``hold`` keeps it open however long the silence is.
"""

import logging
import time
from collections import deque
from collections.abc import Callable

import numpy

from interviewer.logs import log_event
from interviewer.speech import SAMPLE_RATE

FRAME = 512  # samples, 32 ms: what Silero VAD works with at 16 kHz
FRAME_BYTES = 2 * FRAME
FRAME_SECONDS = FRAME / SAMPLE_RATE
SPEECH, STILL_SPEECH = 0.5, 0.35  # Silero's own thresholds: to start, and to go on
# To start while the interviewer's voice plays, which can leak into the microphone: so many of the
# last frames must be this clear. A click or a short echo is not. Tried in the voice prototype.
OVER_VOICE, CLEAR, LAST = 0.7, 4, 8
UNCLEAR = 30  # frames, about 1 s: the most that is kept of a beginning that is not clear yet
# Seconds of each silence that are kept at its beginning and at its end. The first and last sounds
# of speech are often soft, and Whisper cuts long answers at a pause. The rest of the silence is
# left out, because Whisper can hear words in it that nobody said.
KEPT_AFTER, KEPT_BEFORE = 0.3, 0.2
# Seconds of silence after which the user may be done, so that the reply is prepared, or half of the
# silence that ends the turn if that is less. By then all that goes to Whisper is there, and until
# the usual end there is more time than Claude needs to begin, about 1 s (R25).
MAYBE_DONE = 1.0

# A frame of 16-bit sound, to how likely it is speech, from 0 to 1. It remembers the frames before.
SpeechChance = Callable[[bytes], float]


def load_vad() -> Callable[[], SpeechChance]:
    """Load Silero VAD, the copy that comes with faster-whisper. Each call of what this returns
    gives one for a new stretch of sound, without a memory of the sound before."""
    from faster_whisper.vad import get_vad_model  # takes a second

    start = time.perf_counter()
    session = get_vad_model().session

    def fresh() -> SpeechChance:
        state = {name: numpy.zeros((1, 1, 128), "float32") for name in ("h", "c")}
        before = numpy.zeros(64, "float32")  # the model also wants the end of the frame before

        def chance(frame: bytes) -> float:
            nonlocal before
            samples = numpy.frombuffer(frame, "<i2").astype("float32") / 32768
            sound = numpy.concatenate([before, samples])[None]
            output, state["h"], state["c"] = session.run(None, {"input": sound, **state})
            before = samples[-64:]
            return float(output.squeeze())

        return chance

    log_event(logging.INFO, "vad.load", seconds=round(time.perf_counter() - start, 3))
    return fresh


class SpokenTurn:
    """One spoken answer, from the first speech until ``over``."""

    def __init__(self, chance: SpeechChance, pause: float) -> None:
        self._chance = chance
        self._pause = pause  # seconds of silence that end the turn
        # Sound that was not looked at yet: less than a frame, or what came after the end of the
        # turn in the same piece. The next turn begins with it.
        self.rest = b""
        # The end of the silence, which only counts if speech follows.
        self._before: deque[bytes] = deque()
        self._maybe: list[float] = []  # the chances since it may be speech, while it is not clear
        self._over_voice = False
        self._talking = False
        self._held = False
        self._seconds = 0.0  # since the turn began
        self._silence = 0.0  # since the last speech
        self._waited = 0.0  # the part of it that counts: not while the turn was held
        self._longest = 0.0  # silence that did not end the turn
        self.began = False
        self.noticed_after = 0.0  # seconds of speech until it was clear enough to begin
        self.over = False

    def feed(self, sound: bytes) -> bytes:
        """Take the next sound, and give the part of it, and of the silence before it, to be heard.

        What comes after the end of the turn stays in ``rest``.
        """
        self.rest += sound
        heard = b""
        while len(self.rest) >= FRAME_BYTES and not self.over:
            frame, self.rest = self.rest[:FRAME_BYTES], self.rest[FRAME_BYTES:]
            heard += self._frame(frame)
        return heard

    @property
    def paused(self) -> bool:
        """Whether the user may be done, but the turn is not over. Never while it is held."""
        return not self.over and self._waited >= min(MAYBE_DONE, self._pause / 2)

    def hold(self, on: bool) -> None:
        """While it is on, no silence ends the turn. The wait starts anew when it goes off."""
        self._held = on

    def over_voice(self, on: bool) -> None:
        """While it is on, the interviewer's voice plays, so speech must begin more clearly."""
        self._over_voice = on

    def end(self) -> bytes:
        """End the turn now, also while it is held. Gives the last sound to be heard.

        Without any speech so far there is no answer to end, and nothing happens.
        """
        if not self.began or self.over:
            return b""
        heard = b""
        if self._talking:
            heard, self.rest = self.rest, b""
        self._finish("key")
        return heard

    def _frame(self, frame: bytes) -> bytes:
        self._talking = self._is_speech(self._chance(frame))
        if self.began:
            self._seconds += FRAME_SECONDS
        if self._talking:
            if not self.began:
                self.began = True
                self._seconds = FRAME_SECONDS
                self.noticed_after = round(len(self._maybe) * FRAME_SECONDS, 3)
                log_event(logging.INFO, "vad.speech_start")
            self._longest = max(self._longest, self._silence)
            self._silence = self._waited = 0.0
            heard = b"".join([*self._before, frame])
            self._before.clear()
            return heard
        if not self.began:
            self._keep(frame)
            return b""
        self._silence += FRAME_SECONDS
        self._waited = 0.0 if self._held else self._waited + FRAME_SECONDS
        if self._waited >= self._pause:
            self._finish("silence")
        if self._silence <= KEPT_AFTER:
            return frame
        self._keep(frame)
        return b""

    def _is_speech(self, chance: float) -> bool:
        if self._talking:
            return chance >= STILL_SPEECH
        self._maybe = [*self._maybe[1 - UNCLEAR :], chance] if chance >= STILL_SPEECH else []
        if not self._over_voice:
            return chance >= SPEECH
        return sum(value >= OVER_VOICE for value in self._maybe[-LAST:]) >= CLEAR

    def _keep(self, frame: bytes) -> None:
        self._before.append(frame)
        while len(self._before) > round(KEPT_BEFORE / FRAME_SECONDS) + len(self._maybe):
            self._before.popleft()

    def _finish(self, reason: str) -> None:
        self.over = True
        log_event(
            logging.INFO,
            "vad.turn_end",
            reason=reason,
            seconds=round(self._seconds, 1),  # with the silence at the end
            silence=round(self._silence, 1),
            longest_pause=round(self._longest, 1),
        )
