// The interview: Claude's questions appear as they arrive, and what is typed is the answer.
// src/interviewer/controller.py is the other side.
import { ask, explain } from "./api";
import { element, find } from "./dom";
import type { ClientMessage, Control, ServerMessage, State } from "./protocol";
import { follow } from "./results";
import * as speaker from "./speaker";
import * as voice from "./voice";

const TYPING_MS = 5000; // well below the silence after which the interview goes on

const begin = find<HTMLFormElement>("#begin");
const contents = find<HTMLSelectElement>("#contents");
const start = find<HTMLButtonElement>("#start");
const turns = find("#turns");
const form = find<HTMLFormElement>("#chat");
const input = find<HTMLTextAreaElement>("#answer");
const send = find<HTMLButtonElement>("#send");
const retry = find<HTMLButtonElement>("#retry-turn");
const finish = find<HTMLButtonElement>("#finish");
const status = find("#chat-state");

let socket: WebSocket | null = null; // while the app is connected
let state: State["state"] = "idle";
let speech: HTMLElement | null = null; // what Claude says, until it is complete
let last: HTMLElement | null = null; // what Claude said last
let question = 0; // the number of the one to answer
let timeUp = 0; // when, and how many seconds there are after that
let grace = 0;
let waiting = false; // the user said so, and has not answered yet
let told = 0; // when the app was last told that the user is typing

/** Change what the chat shows, and stay at its end unless the user has scrolled up. */
function change(work: () => void): void {
  const atEnd = turns.scrollHeight - turns.scrollTop - turns.clientHeight < 40;
  work();
  if (atEnd) turns.scrollTop = turns.scrollHeight;
}

function add(who: string, name: string, text: string): HTMLElement {
  const said = element("p", {}, text);
  change(() => turns.append(element("div", { className: `turn ${who}` }, element("h3", {}, name), said)));
  return said;
}

const tell = (message: ClientMessage) => socket?.send(JSON.stringify(message));

function show(now: State["state"], what = ""): void {
  state = now;
  waiting = false;
  if (state === "idle" || state === "busy") {
    if (speech) interrupted(speech);
    speech = null;
  }
  begin.hidden = state !== "idle";
  form.hidden = state === "idle";
  start.disabled = !socket || !contents.value;
  send.disabled = state !== "listening";
  retry.hidden = state !== "failed";
  if (state === "idle") voice.forget();
  status.textContent = what;
}

function interrupted(said: HTMLElement): void {
  const name = said.previousElementSibling!;
  if (!name.textContent!.endsWith(")")) name.append(" (interrupted)");
}

/** The user speaks or types: the interviewer is silent at once. Whether it was speaking. */
function bargeIn(by: "speech" | "typing"): boolean {
  if (!speaker.active()) return false;
  speaker.bargeIn(by);
  if (last) interrupted(last);
  return true;
}

function timeLeft(): string {
  const seconds = Math.ceil((timeUp - Date.now()) / 1000);
  if (seconds <= 0) {
    return `The time is up. Send your last answer within ${Math.max(0, seconds + grace)} seconds.`;
  }
  const minutes = Math.ceil(seconds / 60);
  const left = `About ${minutes} ${minutes === 1 ? "minute" : "minutes"} left.`;
  return waiting ? `${left} The interviewer waits for your answer.` : left;
}

/** Else the app takes a slow answer for silence. */
function typing(): void {
  if (state !== "listening" || !(input.value.trim() || voice.active()) || Date.now() - told < TYPING_MS) return;
  told = Date.now();
  tell({ type: "typing", question });
}

/** Else the time that the voice needs for a question counts as silence too. */
function playing(): void {
  if (state === "listening") tell({ type: "playing", question });
}

/** What the user said is no answer, or one that needs no look at its text. */
function control(said: Control, text: string): void {
  tell({ type: "control", control: said, question });
  if (said === "wait") {
    waiting = true; // the app does the waiting, this only says so
    tick();
  } else if (said !== "repeat") {
    input.value = text;
    form.requestSubmit();
  }
}

function tick(): void {
  typing();
  if (speaker.active()) playing();
  if (state === "listening" && status.textContent !== timeLeft()) status.textContent = timeLeft();
}

async function loadContents(): Promise<void> {
  try {
    const names = await ask<string[]>("/trees");
    const before = contents.value;
    contents.replaceChildren(...names.map((name) => element("option", {}, name)));
    if (names.includes(before)) contents.value = before;
    find("#no-contents").hidden = names.length > 0;
  } catch (error) {
    add("problem-note", "App", explain(error));
  }
  start.disabled = !socket || !contents.value;
}

export function connected(now: WebSocket): void {
  socket = now;
  speaker.connected();
}

export function disconnected(): void {
  socket = null;
  speaker.disconnected();
  if (state !== "idle") {
    add("problem-note", "App", "The connection to the app was lost, so the interview is over. What was said until then is saved.");
  }
  show("idle");
}

export function receive(message: ServerMessage): void {
  if (message.type === "state") {
    if (message.state === "listening") {
      question = message.question!;
      timeUp = Date.now() + message.seconds_left! * 1000;
      grace = message.grace_seconds!;
      show("listening", timeLeft());
      voice.canAnswer(question);
      told = 0;
      typing(); // it may have been typed before
    } else {
      show(message.state, message.state === "busy" ? "Claude is thinking…" : "");
      if (message.state === "failed") voice.keepForLater();
    }
    if (message.state === "idle") void loadContents();
  } else if (message.type === "text") {
    speech ??= last = add("claude", "Interviewer", "");
    change(() => speech!.append(message.text));
  } else if (message.type === "end") {
    speech = null;
  } else if (message.type === "note") {
    const said = add("note", "App", message.message);
    if (message.interview) {
      const link = element("a", { href: "#results-page" }, "Results");
      change(() => said.append(". Claude grades it now, and its report opens here in a few minutes: see the page ", link, "."));
      follow(message.interview);
    }
  } else if (message.type === "microphone") {
    voice.switched(message.on);
  } else if (message.type === "voice") {
    speaker.switched(message.on);
  } else if (message.type === "speech") {
    speaker.speech(message.on);
  } else if (message.type === "audio") {
    speaker.play(message);
  } else if (message.type === "interrupt") {
    speaker.stop();
  } else if (message.type === "heard") {
    voice.heard(message, !message.final && bargeIn("speech"));
    typing();
  } else if (message.type === "error") {
    add("problem-note", "App", message.message);
  }
}

begin.addEventListener("submit", (event) => {
  event.preventDefault();
  if (!socket || state !== "idle" || !contents.value) return;
  turns.replaceChildren();
  follow("");
  tell({ type: "start", content: contents.value });
  show("busy", "The interview starts…");
  input.value = "";
  input.focus();
});

form.addEventListener("submit", (event) => {
  event.preventDefault();
  if (state !== "listening" || voice.sendWhenOver(question)) return;
  const text = input.value.trim();
  if (!text) return;
  bargeIn("typing"); // the text can be from before the voice began
  add("you", "You", text);
  turns.scrollTop = turns.scrollHeight;
  tell({ type: "answer", text, question });
  show("busy", "Claude is thinking…");
  input.value = "";
  input.focus();
});

retry.addEventListener("click", () => {
  tell({ type: "retry" });
  show("busy", "Trying again…");
});
finish.addEventListener("click", () => {
  if (confirm("End the interview now? You cannot go on with it later.")) tell({ type: "finish" });
});

const problem = (message: string) => void add("problem-note", "App", message);

voice.start({
  tell,
  toAnswer: () => (state === "listening" ? question : 0),
  problem,
  control,
});
speaker.start({ tell, done: playing, problem });
input.addEventListener("input", () => {
  bargeIn("typing");
  typing();
});
setInterval(tick, TYPING_MS);
input.addEventListener("keydown", (event) => {
  // isComposing: Enter then only picks a character, such as in Japanese.
  if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
  event.preventDefault();
  form.requestSubmit();
});
addEventListener("beforeunload", (event) => {
  if (state !== "idle") event.preventDefault(); // it would end the interview
});
