// The chat: what is typed goes to Claude, and the answer appears as it arrives.
// src/interviewer/chat.py is the other side.
import { element, find } from "./dom";
import type { ClientMessage, ServerMessage } from "./protocol";

const turns = find("#turns");
const form = find<HTMLFormElement>("#chat");
const input = find<HTMLTextAreaElement>("#answer");
const send = find<HTMLButtonElement>("#send");
const state = find("#chat-state");

let socket: WebSocket | null = null; // while the app is connected
let answer: HTMLElement | null = null; // the one that is arriving
let begun = false; // something was said since the app was connected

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

const note = (text: string) => add("note", "App", text);

/** Without an answer that is arriving when it has ended. */
function setAnswer(now: HTMLElement | null): void {
  if (answer?.textContent === "") answer.parentElement!.remove();
  answer = now;
  state.textContent = answer ? "Claude is answering…" : "";
  send.disabled = !socket || !!answer;
}

export function connected(now: WebSocket): void {
  socket = now;
  setAnswer(null);
}

export function disconnected(): void {
  socket = null;
  setAnswer(null);
  if (begun) {
    note("The connection to the app was lost. The conversation starts over: Claude does not know what was said above.");
  }
  begun = false;
}

export function receive(message: ServerMessage): void {
  if (message.type === "text") {
    change(() => answer?.append(message.text));
  } else if (message.type === "end") {
    setAnswer(null);
  } else if (message.type === "error") {
    setAnswer(null);
    note(message.message);
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = input.value.trim();
  if (!text || !socket || answer) return;
  add("you", "You", text);
  turns.scrollTop = turns.scrollHeight;
  setAnswer(add("claude", "Claude", ""));
  socket.send(JSON.stringify({ type: "text", text } satisfies ClientMessage));
  begun = true;
  input.value = "";
  input.focus();
});

input.addEventListener("keydown", (event) => {
  // isComposing: Enter then only picks a character, such as in Japanese.
  if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
  event.preventDefault();
  form.requestSubmit();
});
