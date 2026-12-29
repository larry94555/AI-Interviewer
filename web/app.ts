import * as chat from "./chat";
import { find } from "./dom";
import type { ServerMessage } from "./protocol";
import * as settings from "./settings";
import { start } from "./tree";

const RECONNECT_MS = 2000;

const status = find("#status");
const pages = document.querySelectorAll<HTMLElement>("[data-page]");
const links = document.querySelectorAll<HTMLAnchorElement>("nav a");

/** Show the page that the address names, else the first. The others keep what was typed there. */
function showPage(): void {
  const names = Array.from(pages, (page) => page.dataset.page);
  const wanted = location.hash.slice(1);
  const name = names.includes(wanted) ? wanted : names[0];
  for (const page of pages) page.hidden = page.dataset.page !== name;
  for (const link of links) link.ariaCurrent = link.hash === `#${name}` ? "page" : null;
}

function show(text: string, connected: boolean): void {
  status.textContent = text;
  status.classList.toggle("connected", connected);
}

function connect(): void {
  const socket = new WebSocket(`ws://${location.host}/ws`);
  socket.onmessage = (event: MessageEvent<string>) => {
    const message = JSON.parse(event.data) as ServerMessage;
    if (message.type === "hello") {
      show(`Connected (version ${message.version})`, true);
      chat.connected(socket);
      void settings.load(); // also after the app was started again, with other settings
    } else {
      chat.receive(message);
    }
  };
  // Also when the connection could not be made at all.
  socket.onclose = () => {
    show("Not connected. Start the app again with: interviewer serve", false);
    chat.disconnected();
    setTimeout(connect, RECONNECT_MS);
  };
}

addEventListener("hashchange", showPage);
showPage();
connect();
void start();
