// The voice of the interviewer: plays the sound that the app makes of what Claude says, one piece
// after the other. src/interviewer/voice.py is the other side.
import { find } from "./dom";
import type { Audio, ClientMessage } from "./protocol";

type Chat = {
  tell: (message: ClientMessage) => void;
  done: () => void; // the voice has said all, or was stopped
  problem: (message: string) => void;
};

const box = find<HTMLInputElement>("#voice");
const line = find("#voice-state");
const KEY = "voice"; // the browser remembers the choice
const CHECK_MS = 5000;

let chat: Chat;
let ready = false; // the app has the voice
let coming = false; // the app has not sent all the sound yet
let context: AudioContext | null = null;
let free = 0; // when all that came until now has been played
let clock = -1; // of the context, when it was last checked
const sounds = new Set<AudioBufferSourceNode>(); // those that are not over
let played: { from: number; to: number }[] = []; // when each sound of this text is, by the context
let brokenOff = false; // the user broke in: what still arrives of this text is not played
let heard = false; // the app knows that the voice can be heard

/** Until all is said, also while nothing is heard because the next sound is still being made. */
export const active = () => coming || sounds.size > 0;

function show(): void {
  if (!box.checked) line.textContent = "";
  else if (!ready) line.textContent = "The voice starts. The first time, the app downloads it, about 350 MB…";
  else line.textContent = active() ? "Speaking…" : "The voice is on.";
}

/** Do something that can end what the voice says. */
function change(work: () => void): void {
  const before = active();
  work();
  if (before && !active()) {
    if (heard) chat.tell({ type: "speech", on: false });
    heard = false;
    chat.done();
  }
  show();
}

/** The app begins to make the sound of something, or has sent all of it. */
export function speech(on: boolean): void {
  if (on) {
    played = [];
    brokenOff = false;
  }
  change(() => (coming = on && box.checked));
}

export function play(audio: Audio): void {
  if (!box.checked || brokenOff) return; // it crossed with the end of the voice
  try {
    const bytes = Uint8Array.from(atob(audio.pcm), (character) => character.charCodeAt(0));
    const samples = Float32Array.from(new Int16Array(bytes.buffer), (sample) => sample / 32768);
    // Only now: before the user has clicked something, the browser lets no page make a sound.
    context ??= new AudioContext();
    const buffer = context.createBuffer(1, samples.length, audio.rate);
    buffer.copyToChannel(samples, 0);
    const sound = new AudioBufferSourceNode(context, { buffer });
    sound.connect(context.destination);
    sound.onended = () => change(() => sounds.delete(sound));
    const from = Math.max(context.currentTime, free);
    sound.start(from);
    free = from + buffer.duration;
    sounds.add(sound);
    played.push({ from, to: free });
    if (!heard) chat.tell({ type: "speech", on: true });
    heard = true;
    show();
  } catch (error) {
    fail((error as Error).message);
  }
}

export function stop(): void {
  change(() => {
    for (const sound of sounds) sound.stop();
    sounds.clear();
    coming = false;
    free = 0;
  });
}

/** The user breaks in: be silent at once, and tell the app how much was heard. */
export function bargeIn(by: "speech" | "typing"): void {
  brokenOff = true;
  const now = context?.currentTime ?? 0;
  for (const sound of sounds) sound.stop();
  const seconds = played.reduce((sum, { from, to }) => sum + Math.max(0, Math.min(now, to) - from), 0);
  // Before `stop`, which tells the app that the voice is over.
  chat.tell({ type: "barge_in", by, played: seconds, delay: context?.outputLatency ?? 0 });
  stop();
}

/** The browser cannot play it. The interview goes on as text. */
function fail(why: string): void {
  chat.tell({ type: "voice", on: false });
  switched(false);
  void context?.close();
  context = null;
  chat.problem(`The voice is off: the browser cannot play its sound: ${why}`);
}

/** Without this, a sound that never goes on, such as without a loudspeaker, would never end. */
function check(): void {
  const before = clock;
  clock = context?.currentTime ?? -1;
  if (sounds.size > 0 && clock === before) fail("it does not go on");
}

/** The app has the voice, or there is none. */
export function switched(on: boolean): void {
  ready = on;
  if (!on) {
    box.checked = false;
    localStorage.removeItem(KEY);
    stop();
  }
  show();
}

export function connected(): void {
  if (box.checked) chat.tell({ type: "voice", on: true });
  show();
}

export function disconnected(): void {
  ready = false;
  stop();
}

export function start(now: Chat): void {
  chat = now;
  box.checked = localStorage.getItem(KEY) === "on";
  box.addEventListener("change", () => {
    chat.tell({ type: "voice", on: box.checked });
    if (!box.checked) return switched(false);
    localStorage.setItem(KEY, "on");
    ready = false;
    show();
  });
  setInterval(check, CHECK_MS);
}
