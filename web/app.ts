import type { ServerMessage } from "./protocol";
import { start } from "./tree";

const RECONNECT_MS = 2000;

const status = document.querySelector<HTMLElement>("#status")!;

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
    } else if (message.type === "error") {
      console.error(message.message);
    }
  };
  // Also when the connection could not be made at all.
  socket.onclose = () => {
    show("Not connected. Start the app again with: interviewer serve", false);
    setTimeout(connect, RECONNECT_MS);
  };
}

connect();
void start();
