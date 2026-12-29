// The messages between the page and the server, as JSON over one WebSocket.
// src/interviewer/protocol.py holds the same messages, and says what each is for: change both together.

type Text = { type: "text"; text: string };
type Audio = { type: "audio"; rate: number; pcm: string }; // pcm is base64
type Interrupt = { type: "interrupt" };

export type ClientMessage = Text | Audio | Interrupt;
export type ServerMessage =
  | { type: "hello"; version: string }
  | Text
  | { type: "end" }
  | Audio
  | Interrupt
  | { type: "error"; message: string };
