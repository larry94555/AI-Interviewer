// The messages between the page and the server, as JSON over one WebSocket.
// src/interviewer/protocol.py holds the same messages, and says what each is for: change both together.

type Text = { type: "text"; text: string };
export type Audio = { type: "audio"; rate: number; pcm: string }; // pcm is base64
type Microphone = { type: "microphone"; on: boolean };
type Voice = { type: "voice"; on: boolean };
type Speech = { type: "speech"; on: boolean };
type Interrupt = { type: "interrupt" };
type BargeIn = { type: "barge_in"; by: "speech" | "typing"; played: number; delay: number };

export type State = {
  type: "state";
  state: "idle" | "busy" | "listening" | "failed";
  question: number | null;
  seconds_left: number | null;
  grace_seconds: number | null;
};

export type Control = "wait" | "repeat" | "rephrase" | "skip";
export type Heard = {
  type: "heard";
  turn: number;
  text: string;
  final: boolean;
  paused: boolean;
  complete: boolean;
  control: Control | null;
};

export type ClientMessage =
  | { type: "start"; content: string }
  | { type: "answer"; text: string; question: number }
  | { type: "prepare"; text: string; question: number }
  | { type: "typing"; question: number }
  | { type: "playing"; question: number }
  | { type: "retry" }
  | { type: "finish" }
  | Microphone
  | { type: "hold"; on: boolean }
  | { type: "end_turn" }
  | Voice
  | Speech
  | Audio
  | { type: "control"; control: Control; question: number }
  | BargeIn;
export type ServerMessage =
  | { type: "hello"; version: string }
  | State
  | Text
  | { type: "end" }
  | Microphone
  | Heard
  | Voice
  | Speech
  | Audio
  | Interrupt
  | { type: "note"; message: string; interview: string | null }
  | { type: "error"; message: string };
