// The messages between the page and the server, as JSON over one WebSocket.
// src/interviewer/protocol.py holds the same messages, and says what each is for: change both together.

type Text = { type: "text"; text: string };
type Audio = { type: "audio"; rate: number; pcm: string }; // pcm is base64
type Interrupt = { type: "interrupt" };

export type State = {
  type: "state";
  state: "idle" | "busy" | "listening" | "failed";
  question: number | null;
  seconds_left: number | null;
  grace_seconds: number | null;
};

export type ClientMessage =
  | { type: "start"; content: string }
  | { type: "answer"; text: string; question: number }
  | { type: "typing"; question: number }
  | { type: "retry" }
  | { type: "finish" }
  | Audio
  | Interrupt;
export type ServerMessage =
  | { type: "hello"; version: string }
  | State
  | Text
  | { type: "end" }
  | Audio
  | Interrupt
  | { type: "note"; message: string; interview: string | null }
  | { type: "error"; message: string };
