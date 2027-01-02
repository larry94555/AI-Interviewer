// Spoken answers: the line above the box shows what is heard, and once the user has stopped, the
// text goes into the box, where it can be corrected. src/interviewer/microphone.py is the other side.
import { find } from "./dom";
import { open, RATE } from "./microphone";
import type { ClientMessage, Control, Heard } from "./protocol";

type Chat = {
  tell: (message: ClientMessage) => void;
  toAnswer: () => number; // the number of the question that can be answered now, else 0
  problem: (message: string) => void;
  control: (control: Control, text: string) => void;
};

const form = find<HTMLFormElement>("#chat");
const input = find<HTMLTextAreaElement>("#answer");
const button = find<HTMLButtonElement>("#microphone");
const line = find("#hearing");
const keys = find("#speaking");
const sendSpoken = find<HTMLInputElement>("#send-spoken");

let chat: Chat;
let state: "off" | "starting" | "on" = "off";
let attempt = 0; // so that one that was given up does not go on
let close = () => {}; // the microphone of the browser
let turn = 0; // what the user says now, 0 if nothing
let text = ""; // of it, so far
let held = false;
const NEXT = -1;
// The question that is answered once the text is complete. 0: the user sends it. NEXT: the one that
// the app will give, because the user broke into what Claude was writing.
let sendFor = 0;
let check = false; // the text in the box can lack something

function show(now = state): void {
  state = now;
  button.textContent = state === "off" ? "Turn on the microphone" : "Turn off the microphone";
  button.disabled = state === "starting";
  keys.hidden = state !== "on";
  line.hidden = state === "off" && !turn && !check;
  if (state === "starting") {
    line.textContent = "The microphone starts. The first time, the app downloads Whisper, about 150 MB…";
  } else if (turn) {
    line.textContent = `${held ? "Held open" : "Hearing you"}: ${text || "…"}`;
  } else if (check) {
    line.textContent = "Some of what you said can be missing. Please check the text before you send it.";
  } else {
    line.textContent = held ? "Held open." : "The microphone is on. Just speak.";
  }
}

/** Whether the user is speaking, or holds the key to think. */
export const active = () => turn > 0 || held;

async function turnOn(): Promise<void> {
  const mine = ++attempt;
  show("starting");
  let ready = false;
  try {
    const opened = await open(
      (pcm) => state === "on" && chat.tell({ type: "audio", rate: RATE, pcm }),
      () => {
        if (!ready) return;
        stop();
        chat.problem("The browser lost the microphone, so it is off.");
      },
    );
    if (mine !== attempt) return opened(); // the interview ended meanwhile
    ready = true;
    close = opened;
    chat.tell({ type: "microphone", on: true });
  } catch (error) {
    if (mine !== attempt) return;
    show("off");
    chat.problem(`The browser does not give the app the microphone: ${(error as Error).message}. Look at the microphone icon in the address bar, and at the privacy settings of Windows.`);
  }
}

/** The app is ready to hear, or it cannot. */
export function switched(on: boolean): void {
  if (!on) stop();
  else if (state === "starting") {
    show("on");
    input.focus(); // else Enter would press the button again
  }
}

export function stop(): void {
  if (state === "off") return;
  attempt++;
  sendFor = 0; // the user may not be done, such as when the microphone is lost
  close();
  close = () => {};
  hold(false);
  chat.tell({ type: "microphone", on: false });
  show("off");
}

/** The interview is over, and with it what was not sent. */
export function forget(): void {
  stop();
  turn = sendFor = 0;
  check = false;
  show();
}

function hold(on: boolean): void {
  if (held === on) return;
  held = on;
  chat.tell({ type: "hold", on });
  show();
}

/** What is in the box, and what was said after it. */
const withBox = (said: string) => [input.value.trimEnd(), said].filter(Boolean).join(" ");

/** `brokeIn`: with this, the user has stopped the interviewer. */
export function heard(message: Heard, brokeIn: boolean): void {
  if (form.hidden) return; // the interview is over
  if (!message.final) {
    if (message.turn < turn) return; // its text is still being made, but the user goes on already
    // Only what is said after the question or into it, and not when the user has written something.
    // Nor what the app tells only after the microphone is off: the user may not have been done.
    const mayArm = state === "on" && (message.turn > turn || brokeIn) && sendSpoken.checked;
    if (mayArm && !input.value.trim()) sendFor ||= chat.toAnswer() || (brokeIn ? NEXT : 0);
    turn = message.turn;
    text = message.text;
    show();
    const question = chat.toAnswer();
    if (message.paused && question) chat.tell({ type: "prepare", text: withBox(text), question });
    return;
  }
  if (message.control && isControl(message, message.control)) {
    if (message.turn === turn) turn = sendFor = 0;
    chat.control(message.control, message.text);
    show();
    return;
  }
  if (message.text) input.value = withBox(message.text);
  if (!message.complete) {
    check = true;
    sendFor = 0;
  }
  if (message.turn === turn) {
    turn = 0; // else the user goes on already
    if (sendFor !== NEXT) sendIt(); // else the app is not ready for it yet
  }
  show();
}

/** Else it is text like any other, which the user can correct. */
function isControl(message: Heard, control: Control): boolean {
  if (state !== "on" || !chat.toAnswer()) return false;
  if (control === "wait") return true;
  if (message.turn !== turn) return false; // the user goes on already
  return control === "repeat" || !input.value.trim(); // what the user has written is not skipped
}

function sendIt(): void {
  const send = sendFor && sendFor === chat.toAnswer();
  sendFor = 0;
  if (send) form.requestSubmit();
}

/** The app waits for an answer to this question now. */
export function canAnswer(question: number): void {
  if (sendFor !== NEXT) return;
  sendFor = question;
  if (!turn) sendIt(); // the text was complete before the app was ready
}

/** Claude failed, so the next question is not the one that the user broke into. */
export function keepForLater(): void {
  if (sendFor === NEXT) sendFor = 0;
}

/** Whether the user still speaks. Then that ends now, and the answer is sent with all of it. */
export function sendWhenOver(question: number): boolean {
  check = false;
  if (turn) {
    sendFor = question;
    chat.tell({ type: "end_turn" });
  }
  show();
  return turn > 0;
}

export function start(now: Chat): void {
  chat = now;
  button.addEventListener("click", () => (state === "on" ? stop() : void turnOn()));
  input.addEventListener("input", () => (sendFor = 0)); // the user corrects it
  const mine = () => state === "on" && input.checkVisibility();
  addEventListener("keydown", (event) => {
    if (!mine() || event.isComposing) return;
    if (event.key === "Control") hold(true);
    else if (event.key === "Escape") chat.tell({ type: "end_turn" });
  });
  addEventListener("keyup", (event) => event.key === "Control" && hold(false));
  addEventListener("blur", () => hold(false)); // the key can go up where the page does not see it
}
