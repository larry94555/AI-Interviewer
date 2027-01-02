// The voice of the interviewer: plays the sound that the app makes of what Claude says, one piece
// after the other. src/interviewer/voice.py is the other side.
import { find } from "./dom";
import type { Audio, ClientMessage } from "./protocol";

const box = find<HTMLInputElement>("#voice");
const line = find("#voice-state");
const KEY = "voice"; // the browser remembers the choice

let tell: (message: ClientMessage) => void;
let done: () => void; // all was played
let ready = false; // the app has the voice
let context: AudioContext | null = null;
let free = 0; // when all that came until now has been played
const sounds = new Set<AudioBufferSourceNode>(); // those that are not over

export const playing = () => sounds.size > 0;

function show(): void {
  if (!box.checked) line.textContent = "";
  else if (!ready) line.textContent = "The voice starts. The first time, the app downloads it, about 350 MB…";
  else line.textContent = playing() ? "Speaking…" : "The voice is on.";
}

export function play(audio: Audio): void {
  const bytes = Uint8Array.from(atob(audio.pcm), (character) => character.charCodeAt(0));
  const samples = Float32Array.from(new Int16Array(bytes.buffer), (sample) => sample / 32768);
  // Only now: before the user has clicked something, the browser lets no page make a sound.
  context ??= new AudioContext();
  const buffer = context.createBuffer(1, samples.length, audio.rate);
  buffer.copyToChannel(samples, 0);
  const sound = new AudioBufferSourceNode(context, { buffer });
  sound.connect(context.destination);
  sound.onended = () => {
    if (!sounds.delete(sound) || playing()) return;
    done();
    show();
  };
  const from = Math.max(context.currentTime, free);
  free = from + buffer.duration;
  sounds.add(sound);
  sound.start(from);
  show();
}

export function stop(): void {
  for (const sound of sounds) sound.stop();
  sounds.clear();
  free = 0;
  show();
}

/** The app has the voice, or it cannot. */
export function switched(on: boolean): void {
  ready = on;
  if (!on) {
    box.checked = false;
    localStorage.removeItem(KEY);
  }
  show();
}

export function connected(): void {
  if (box.checked) tell({ type: "voice", on: true });
  show();
}

export function disconnected(): void {
  ready = false;
  stop();
}

export function start(send: (message: ClientMessage) => void, whenDone: () => void): void {
  tell = send;
  done = whenDone;
  box.checked = localStorage.getItem(KEY) === "on";
  box.addEventListener("change", () => {
    if (box.checked) localStorage.setItem(KEY, "on");
    else localStorage.removeItem(KEY);
    ready = false;
    tell({ type: "voice", on: box.checked });
    show();
  });
}
