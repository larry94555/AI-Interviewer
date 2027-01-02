// Built from web/*.ts by "npm run build": do not edit. Sources: a59f2f896b16bbe620085507f0f4c98d28ae22c6415188facef02ddc1200e860

// api.ts
var Refused = class extends Error {
};
async function ask(path, method = "GET", body) {
  const response = await fetch(`/api${path}`, { method, body: JSON.stringify(body) });
  if (response.ok) return await response.json();
  const answer = await response.json().catch(() => ({}));
  throw new Refused(answer.error ?? "Something went wrong in the app. Its log says more.");
}
function explain(error) {
  if (error instanceof Refused) return error.message;
  console.error(error);
  return "The app does not answer. Is it still running?";
}

// dom.ts
var find = (selector) => document.querySelector(selector);
function element(tag, properties = {}, ...children) {
  const made = Object.assign(document.createElement(tag), properties);
  made.append(...children);
  return made;
}

// results.ts
var MINUTES = "This takes a few minutes. You can leave this page, but the app must go on running.";
var WORKING = {
  waiting: "It will be graded once another interview is done.",
  grading: `Claude is giving the final grades. ${MINUTES}`,
  scoring: "The app is checking the grades and working out the scores.",
  regrading: `Claude is giving those grades again that did not pass the checks. ${MINUTES}`
};
var OPEN = {
  incomplete: [
    "This interview is not graded, because the last thing said could not be saved. An answer that is missing is not graded, so the scores can be wrong. The report will say so too.",
    "Grade it as it is"
  ],
  "not graded": ["This interview is not graded yet.", "Grade it now"],
  "grading failed": ["Grading failed: it is not finished. The grades so far are saved.", "Go on with the grading"],
  "scoring failed": ["Scoring failed: the grades are saved, but there are no scores of them yet.", "Try again"],
  "no scores": ["There are no scores. The report says why. Once that is mended, try again.", "Try again"],
  provisional: ["The scores are provisional. The report says why, under Checks.", "Try to complete them"],
  "leaks unchecked": [
    "The scores are final, but the check whether the interviewer gave answers away is missing.",
    "Make that check"
  ]
};
var REFRESH_MS = 3e3;
var page = find("[data-page=results-page]");
var chat = find("[data-page=chat-page]");
var interviews = find("#interviews");
var progress = find("#grading");
var place = find("#report");
var message = find("#results-message");
var awaited = "";
var owner = "";
var shown = [];
var visit = 0;
function inline(text2, name) {
  const nodes = [];
  let bold = null;
  const add2 = (node) => bold ? bold.append(node) : nodes.push(node);
  let end = 0;
  const marks = /\\(.)|`([^`]*)`|\[((?:\\.|[^\]\\])*)\]\(([^)]*)\)|\*\*/g;
  for (const mark of text2.matchAll(marks)) {
    add2(document.createTextNode(text2.slice(end, mark.index)));
    end = mark.index + mark[0].length;
    const [, plain, code, label, target] = mark;
    if (plain !== void 0) add2(document.createTextNode(plain));
    else if (code !== void 0) add2(element("code", {}, code));
    else if (label !== void 0) {
      const turn2 = target.split("#")[1];
      const href = `/api/interviews/${encodeURIComponent(name)}/transcript${turn2 ? `#${turn2}` : ""}`;
      add2(element("a", { href, target: "_blank" }, ...inline(label, name)));
    } else if (bold) bold = null;
    else nodes.push(bold = element("strong"));
  }
  add2(document.createTextNode(text2.slice(end)));
  return nodes;
}
function table(lines, name) {
  const [head, , ...rows] = lines.map((line4) => line4.slice(2, -2).split(" | "));
  const row = (tag, cells) => element("tr", {}, ...cells.map((cell) => element(tag, {}, ...inline(cell, name))));
  return element(
    "table",
    {},
    element("thead", {}, row("th", head)),
    element("tbody", {}, ...rows.map((cells) => row("td", cells)))
  );
}
function block(text2, name) {
  const lines = text2.split("\n");
  if (text2.startsWith("# ")) return element("h3", {}, ...inline(text2.slice(2), name));
  if (text2.startsWith("## ")) return element("h4", {}, ...inline(text2.slice(3), name));
  if (text2.startsWith("```")) return element("pre", {}, element("code", {}, lines.slice(1, -1).join("\n")));
  if (text2.startsWith("| ")) return table(lines, name);
  if (text2.startsWith("- ")) {
    return element("ul", {}, ...lines.map((line4) => element("li", {}, ...inline(line4.slice(2), name))));
  }
  return element("p", {}, ...inline(text2, name));
}
async function goOn(name, button3) {
  button3.disabled = true;
  try {
    await ask(`/interviews/${encodeURIComponent(name)}/grading`, "POST");
    await refresh();
  } catch (error) {
    if (name === interviews.value) message.textContent = explain(error);
  }
  button3.disabled = false;
}
function howFar(name, { folder, state: state5, error }) {
  if (state5 in WORKING) return [element("p", {}, WORKING[state5])];
  if (state5 === "not over") {
    return [
      element("p", {}, "This interview is not over. If the app stopped during it, confirm with this command that it is over. Then it can be graded here:"),
      element("pre", {}, element("code", {}, `interviewer end "${folder}"`))
    ];
  }
  if (state5 === "rejected") {
    return [
      element("p", {}, "The scores are provisional, because grades were rejected. The report says which, under Checks."),
      element("p", { className: "problem" }, error ?? ""),
      element("p", {}, "To have the whole interview graded anew, move the files ", element("code", {}, "scoring_inputs.jsonl"), " and ", element("code", {}, "grading.json"), " out of this folder. Then a button for it appears here, which uses your Claude plan for all grades:"),
      element("pre", {}, element("code", {}, folder))
    ];
  }
  if (!(state5 in OPEN)) return [];
  const [text2, action] = OPEN[state5];
  const button3 = element("button", { type: "button" }, action);
  button3.addEventListener("click", () => void goOn(name, button3));
  return [
    element("p", {}, text2),
    ...error ? [element("p", { className: "problem" }, error)] : [],
    element("p", {}, button3, " If grades are missing, Claude gives them, which uses your Claude plan.")
  ];
}
function show(name, view2) {
  const now = [JSON.stringify([name, view2.folder, view2.state, view2.error]), JSON.stringify([name, view2.report])];
  if (now[0] !== shown[0]) progress.replaceChildren(...howFar(name, view2));
  if (now[1] !== shown[1]) {
    const blocks = view2.report?.trim().split("\n\n").map((text2) => block(text2, name));
    place.replaceChildren(...blocks ?? []);
  }
  shown = now;
}
function clearOther() {
  if (owner === interviews.value) return;
  owner = interviews.value;
  shown = [];
  progress.replaceChildren();
  place.replaceChildren();
}
async function refresh() {
  const mine = ++visit;
  clearOther();
  try {
    const names = await ask("/interviews");
    if (mine !== visit) return;
    if (names.join("\n") !== Array.from(interviews.options, (option) => option.value).join("\n")) {
      const before = interviews.value;
      interviews.replaceChildren(...names.map((name2) => element("option", {}, name2)));
      if (names.includes(before)) interviews.value = before;
    }
    if (awaited && names.includes(awaited)) interviews.value = awaited;
    clearOther();
    find("#no-interviews").hidden = names.length > 0;
    find("#pick-interview").hidden = names.length === 0;
    const name = interviews.value;
    if (name) {
      const view2 = await ask(`/interviews/${encodeURIComponent(name)}/report`);
      if (mine !== visit) return;
      show(name, view2);
      if (name === awaited && !(view2.state in WORKING)) {
        awaited = "";
        if (!chat.hidden) location.hash = "results-page";
      }
    }
    message.textContent = "";
  } catch (error) {
    if (mine === visit) message.textContent = explain(error);
  }
}
function follow(name) {
  awaited = name;
  if (name) void refresh();
}
interviews.addEventListener("change", () => {
  awaited = "";
  void refresh();
});
addEventListener("hashchange", () => {
  if (location.hash === "#results-page") void refresh();
});
void refresh();
setInterval(() => {
  if (awaited || !page.hidden) void refresh();
}, REFRESH_MS);

// speaker.ts
var box = find("#voice");
var line = find("#voice-state");
var KEY = "voice";
var CHECK_MS = 5e3;
var chat2;
var ready = false;
var coming = false;
var context = null;
var free = 0;
var clock = -1;
var sounds = /* @__PURE__ */ new Set();
var played = [];
var brokenOff = false;
var heard = false;
var active = () => coming || sounds.size > 0;
function show2() {
  if (!box.checked) line.textContent = "";
  else if (!ready) line.textContent = "The voice starts. The first time, the app downloads it, about 350 MB\u2026";
  else line.textContent = active() ? "Speaking\u2026" : "The voice is on.";
}
function change(work) {
  const before = active();
  work();
  if (before && !active()) {
    if (heard) chat2.tell({ type: "speech", on: false });
    heard = false;
    chat2.done();
  }
  show2();
}
function speech(on) {
  if (on) {
    played = [];
    brokenOff = false;
  }
  change(() => coming = on && box.checked);
}
function play(audio) {
  if (!box.checked || brokenOff) return;
  try {
    const bytes = Uint8Array.from(atob(audio.pcm), (character) => character.charCodeAt(0));
    const samples = Float32Array.from(new Int16Array(bytes.buffer), (sample) => sample / 32768);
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
    if (!heard) chat2.tell({ type: "speech", on: true });
    heard = true;
    show2();
  } catch (error) {
    fail(error.message);
  }
}
function stop() {
  change(() => {
    for (const sound of sounds) sound.stop();
    sounds.clear();
    coming = false;
    free = 0;
  });
}
function bargeIn(by) {
  brokenOff = true;
  const now = context?.currentTime ?? 0;
  for (const sound of sounds) sound.stop();
  const seconds = played.reduce((sum, { from, to }) => sum + Math.max(0, Math.min(now, to) - from), 0);
  chat2.tell({ type: "barge_in", by, played: seconds, delay: context?.outputLatency ?? 0 });
  stop();
}
function fail(why) {
  chat2.tell({ type: "voice", on: false });
  switched(false);
  void context?.close();
  context = null;
  chat2.problem(`The voice is off: the browser cannot play its sound: ${why}`);
}
function check() {
  const before = clock;
  clock = context?.currentTime ?? -1;
  if (sounds.size > 0 && clock === before) fail("it does not go on");
}
function switched(on) {
  ready = on;
  if (!on) {
    box.checked = false;
    localStorage.removeItem(KEY);
    stop();
  }
  show2();
}
function connected() {
  if (box.checked) chat2.tell({ type: "voice", on: true });
  show2();
}
function disconnected() {
  ready = false;
  stop();
}
function start(now) {
  chat2 = now;
  box.checked = localStorage.getItem(KEY) === "on";
  box.addEventListener("change", () => {
    chat2.tell({ type: "voice", on: box.checked });
    if (!box.checked) return switched(false);
    localStorage.setItem(KEY, "on");
    ready = false;
    show2();
  });
  setInterval(check, CHECK_MS);
}

// microphone.ts
var RATE = 16e3;
var PIECE = 1024;
var COLLECT = `registerProcessor("collect", class extends AudioWorkletProcessor {
  piece = new Int16Array(${PIECE});
  size = 0;
  process([[samples]]) {
    for (const sample of samples ?? []) {
      this.piece[this.size++] = Math.max(-1, Math.min(1, sample)) * 32767;
      if (this.size === ${PIECE}) {
        this.port.postMessage(this.piece.slice());
        this.size = 0;
      }
    }
    return true;
  }
});`;
async function open(hear, lost) {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true }
  });
  let context2;
  const close2 = () => {
    for (const track of stream.getTracks()) track.stop();
    void context2?.close();
  };
  try {
    context2 = new AudioContext({ sampleRate: RATE });
    const address2 = URL.createObjectURL(new Blob([COLLECT], { type: "text/javascript" }));
    await context2.audioWorklet.addModule(address2);
    URL.revokeObjectURL(address2);
    const collect = new AudioWorkletNode(context2, "collect");
    collect.port.onmessage = ({ data }) => hear(btoa(String.fromCharCode(...new Uint8Array(data.buffer))));
    context2.createMediaStreamSource(stream).connect(collect);
  } catch (error) {
    close2();
    throw error;
  }
  for (const track of stream.getTracks()) track.onended = lost;
  return close2;
}

// voice.ts
var form = find("#chat");
var input = find("#answer");
var button = find("#microphone");
var line2 = find("#hearing");
var keys = find("#speaking");
var sendSpoken = find("#send-spoken");
var chat3;
var state = "off";
var attempt = 0;
var close = () => {
};
var turn = 0;
var text = "";
var held = false;
var NEXT = -1;
var sendFor = 0;
var check2 = false;
function show3(now = state) {
  state = now;
  button.textContent = state === "off" ? "Turn on the microphone" : "Turn off the microphone";
  button.disabled = state === "starting";
  keys.hidden = state !== "on";
  line2.hidden = state === "off" && !turn && !check2;
  if (state === "starting") {
    line2.textContent = "The microphone starts. The first time, the app downloads Whisper, about 150 MB\u2026";
  } else if (turn) {
    line2.textContent = `${held ? "Held open" : "Hearing you"}: ${text || "\u2026"}`;
  } else if (check2) {
    line2.textContent = "Some of what you said can be missing. Please check the text before you send it.";
  } else {
    line2.textContent = held ? "Held open." : "The microphone is on. Just speak.";
  }
}
var active2 = () => turn > 0 || held;
async function turnOn() {
  const mine = ++attempt;
  show3("starting");
  let ready2 = false;
  try {
    const opened = await open(
      (pcm) => state === "on" && chat3.tell({ type: "audio", rate: RATE, pcm }),
      () => {
        if (!ready2) return;
        stop2();
        chat3.problem("The browser lost the microphone, so it is off.");
      }
    );
    if (mine !== attempt) return opened();
    ready2 = true;
    close = opened;
    chat3.tell({ type: "microphone", on: true });
  } catch (error) {
    if (mine !== attempt) return;
    show3("off");
    chat3.problem(`The browser does not give the app the microphone: ${error.message}. Look at the microphone icon in the address bar, and at the privacy settings of Windows.`);
  }
}
function switched2(on) {
  if (!on) stop2();
  else if (state === "starting") {
    show3("on");
    input.focus();
  }
}
function stop2() {
  if (state === "off") return;
  attempt++;
  sendFor = 0;
  close();
  close = () => {
  };
  hold(false);
  chat3.tell({ type: "microphone", on: false });
  show3("off");
}
function forget() {
  stop2();
  turn = sendFor = 0;
  check2 = false;
  show3();
}
function hold(on) {
  if (held === on) return;
  held = on;
  chat3.tell({ type: "hold", on });
  show3();
}
var withBox = (said) => [input.value.trimEnd(), said].filter(Boolean).join(" ");
function heard2(message4, brokeIn) {
  if (form.hidden) return;
  if (!message4.final) {
    if (message4.turn < turn) return;
    const mayArm = state === "on" && (message4.turn > turn || brokeIn) && sendSpoken.checked;
    if (mayArm && !input.value.trim()) sendFor ||= chat3.toAnswer() || (brokeIn ? NEXT : 0);
    turn = message4.turn;
    text = message4.text;
    show3();
    const question2 = chat3.toAnswer();
    if (message4.paused && question2) chat3.tell({ type: "prepare", text: withBox(text), question: question2 });
    return;
  }
  if (message4.control && isControl(message4, message4.control)) {
    if (message4.turn === turn) turn = sendFor = 0;
    chat3.control(message4.control, message4.text);
    show3();
    return;
  }
  if (message4.text) input.value = withBox(message4.text);
  if (!message4.complete) {
    check2 = true;
    sendFor = 0;
  }
  if (message4.turn === turn) {
    turn = 0;
    if (sendFor !== NEXT) sendIt();
  }
  show3();
}
function isControl(message4, control2) {
  if (state !== "on" || !chat3.toAnswer()) return false;
  if (control2 === "wait") return true;
  if (message4.turn !== turn) return false;
  return control2 === "repeat" || !input.value.trim();
}
function sendIt() {
  const send2 = sendFor && sendFor === chat3.toAnswer();
  sendFor = 0;
  if (send2) form.requestSubmit();
}
function canAnswer(question2) {
  if (sendFor !== NEXT) return;
  sendFor = question2;
  if (!turn) sendIt();
}
function keepForLater() {
  if (sendFor === NEXT) sendFor = 0;
}
function sendWhenOver(question2) {
  check2 = false;
  if (turn) {
    sendFor = question2;
    chat3.tell({ type: "end_turn" });
  }
  show3();
  return turn > 0;
}
function start2(now) {
  chat3 = now;
  button.addEventListener("click", () => state === "on" ? stop2() : void turnOn());
  input.addEventListener("input", () => sendFor = 0);
  const mine = () => state === "on" && input.checkVisibility();
  addEventListener("keydown", (event) => {
    if (!mine() || event.isComposing) return;
    if (event.key === "Control") hold(true);
    else if (event.key === "Escape") chat3.tell({ type: "end_turn" });
  });
  addEventListener("keyup", (event) => event.key === "Control" && hold(false));
  addEventListener("blur", () => hold(false));
}

// chat.ts
var TYPING_MS = 5e3;
var begin = find("#begin");
var contents = find("#contents");
var start3 = find("#start");
var turns = find("#turns");
var form2 = find("#chat");
var input2 = find("#answer");
var send = find("#send");
var retry = find("#retry-turn");
var finish = find("#finish");
var status = find("#chat-state");
var socket = null;
var state2 = "idle";
var speech2 = null;
var last = null;
var question = 0;
var timeUp = 0;
var grace = 0;
var waiting = false;
var told = 0;
function change2(work) {
  const atEnd = turns.scrollHeight - turns.scrollTop - turns.clientHeight < 40;
  work();
  if (atEnd) turns.scrollTop = turns.scrollHeight;
}
function add(who, name, text2) {
  const said = element("p", {}, text2);
  change2(() => turns.append(element("div", { className: `turn ${who}` }, element("h3", {}, name), said)));
  return said;
}
var tell = (message4) => socket?.send(JSON.stringify(message4));
function show4(now, what = "") {
  state2 = now;
  waiting = false;
  if (state2 === "idle" || state2 === "busy") {
    if (speech2) interrupted(speech2);
    speech2 = null;
  }
  begin.hidden = state2 !== "idle";
  form2.hidden = state2 === "idle";
  start3.disabled = !socket || !contents.value;
  send.disabled = state2 !== "listening";
  retry.hidden = state2 !== "failed";
  if (state2 === "idle") forget();
  status.textContent = what;
}
function interrupted(said) {
  const name = said.previousElementSibling;
  if (!name.textContent.endsWith(")")) name.append(" (interrupted)");
}
function bargeIn2(by) {
  if (!active()) return false;
  bargeIn(by);
  if (last) interrupted(last);
  return true;
}
function timeLeft() {
  const seconds = Math.ceil((timeUp - Date.now()) / 1e3);
  if (seconds <= 0) {
    return `The time is up. Send your last answer within ${Math.max(0, seconds + grace)} seconds.`;
  }
  const minutes = Math.ceil(seconds / 60);
  const left = `About ${minutes} ${minutes === 1 ? "minute" : "minutes"} left.`;
  return waiting ? `${left} The interviewer waits for your answer.` : left;
}
function typing() {
  if (state2 !== "listening" || !(input2.value.trim() || active2()) || Date.now() - told < TYPING_MS) return;
  told = Date.now();
  tell({ type: "typing", question });
}
function playing() {
  if (state2 === "listening") tell({ type: "playing", question });
}
function control(said, text2) {
  tell({ type: "control", control: said, question });
  if (said === "wait") {
    waiting = true;
    tick();
  } else if (said !== "repeat") {
    input2.value = text2;
    form2.requestSubmit();
  }
}
function tick() {
  typing();
  if (active()) playing();
  if (state2 === "listening" && status.textContent !== timeLeft()) status.textContent = timeLeft();
}
async function loadContents() {
  try {
    const names = await ask("/trees");
    const before = contents.value;
    contents.replaceChildren(...names.map((name) => element("option", {}, name)));
    if (names.includes(before)) contents.value = before;
    find("#no-contents").hidden = names.length > 0;
  } catch (error) {
    add("problem-note", "App", explain(error));
  }
  start3.disabled = !socket || !contents.value;
}
function connected2(now) {
  socket = now;
  connected();
}
function disconnected2() {
  socket = null;
  disconnected();
  if (state2 !== "idle") {
    add("problem-note", "App", "The connection to the app was lost, so the interview is over. What was said until then is saved.");
  }
  show4("idle");
}
function receive(message4) {
  if (message4.type === "state") {
    if (message4.state === "listening") {
      question = message4.question;
      timeUp = Date.now() + message4.seconds_left * 1e3;
      grace = message4.grace_seconds;
      show4("listening", timeLeft());
      canAnswer(question);
      told = 0;
      typing();
    } else {
      show4(message4.state, message4.state === "busy" ? "Claude is thinking\u2026" : "");
      if (message4.state === "failed") keepForLater();
    }
    if (message4.state === "idle") void loadContents();
  } else if (message4.type === "text") {
    speech2 ??= last = add("claude", "Interviewer", "");
    change2(() => speech2.append(message4.text));
  } else if (message4.type === "end") {
    speech2 = null;
  } else if (message4.type === "note") {
    const said = add("note", "App", message4.message);
    if (message4.interview) {
      const link = element("a", { href: "#results-page" }, "Results");
      change2(() => said.append(". Claude grades it now, and its report opens here in a few minutes: see the page ", link, "."));
      follow(message4.interview);
    }
  } else if (message4.type === "microphone") {
    switched2(message4.on);
  } else if (message4.type === "voice") {
    switched(message4.on);
  } else if (message4.type === "speech") {
    speech(message4.on);
  } else if (message4.type === "audio") {
    play(message4);
  } else if (message4.type === "interrupt") {
    stop();
  } else if (message4.type === "heard") {
    heard2(message4, !message4.final && bargeIn2("speech"));
    typing();
  } else if (message4.type === "error") {
    add("problem-note", "App", message4.message);
  }
}
begin.addEventListener("submit", (event) => {
  event.preventDefault();
  if (!socket || state2 !== "idle" || !contents.value) return;
  turns.replaceChildren();
  follow("");
  tell({ type: "start", content: contents.value });
  show4("busy", "The interview starts\u2026");
  input2.value = "";
  input2.focus();
});
form2.addEventListener("submit", (event) => {
  event.preventDefault();
  if (state2 !== "listening" || sendWhenOver(question)) return;
  const text2 = input2.value.trim();
  if (!text2) return;
  bargeIn2("typing");
  add("you", "You", text2);
  turns.scrollTop = turns.scrollHeight;
  tell({ type: "answer", text: text2, question });
  show4("busy", "Claude is thinking\u2026");
  input2.value = "";
  input2.focus();
});
retry.addEventListener("click", () => {
  tell({ type: "retry" });
  show4("busy", "Trying again\u2026");
});
finish.addEventListener("click", () => {
  if (confirm("End the interview now? You cannot go on with it later.")) tell({ type: "finish" });
});
var problem = (message4) => void add("problem-note", "App", message4);
start2({
  tell,
  toAnswer: () => state2 === "listening" ? question : 0,
  problem,
  control
});
start({ tell, done: playing, problem });
input2.addEventListener("input", () => {
  bargeIn2("typing");
  typing();
});
setInterval(tick, TYPING_MS);
input2.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
  event.preventDefault();
  form2.requestSubmit();
});
addEventListener("beforeunload", (event) => {
  if (state2 !== "idle") event.preventDefault();
});

// settings.ts
var form3 = find("#settings");
var fields = find("#settings-fields");
var waiting2 = find("#waiting");
var message2 = find("#settings-message");
var state3 = find("#settings-state");
var save = find("#settings-save");
var discard = find("#settings-discard");
var shown2 = [];
var visit2 = 0;
var changes = () => Object.fromEntries(
  shown2.filter(({ setting, field: field2, before }) => !setting.fixed && field2.value !== before).map(({ setting, field: field2 }) => [setting.name, setting.limits ? Number(field2.value) : field2.value])
);
var changed = () => Object.keys(changes()).length > 0;
function touch() {
  save.disabled = !changed();
  discard.textContent = changed() ? "Discard changes" : "Load again";
  state3.textContent = changed() ? "Not saved yet." : "";
}
function makeField({ name, value, fixed, choices, limits }) {
  const same = { id: `setting-${name}`, disabled: fixed, oninput: touch };
  if (choices.length) {
    const select = element("select", same, ...choices.map((choice) => element("option", {}, choice)));
    select.value = String(value);
    return select;
  }
  const field2 = element("input", { ...same, type: limits ? "number" : "text", required: true });
  if (limits) [field2.min, field2.max] = limits.map(String);
  field2.value = String(value);
  return field2;
}
function origin({ source, fixed, default: usual, limits }) {
  const from = fixed ? `Set by the environment variable ${source}, which wins over the file: change it there.` : source === "default" ? "Not changed." : "Set in the file.";
  return `${from} Default: ${usual}.${limits ? ` From ${limits[0]} to ${limits[1]}.` : ""}`;
}
function show5(view2) {
  shown2 = view2.settings.map((setting) => {
    const field2 = makeField(setting);
    return { setting, field: field2, before: field2.value };
  });
  fields.replaceChildren(
    ...shown2.map(
      ({ setting, field: field2 }) => element(
        "div",
        { className: "setting" },
        element("label", { htmlFor: field2.id }, setting.name),
        element("p", {}, setting.meaning),
        field2,
        element("p", { className: "origin" }, origin(setting))
      )
    )
  );
  find("#settings-file").textContent = view2.file;
  waiting2.hidden = view2.waiting.length === 0;
  waiting2.textContent = `The running app still uses the old value of ${view2.waiting.join(", ")}. To use the new one, press Ctrl+C in the console and start interviewer serve again. Other commands use it at once, when run in the same folder.`;
  touch();
}
async function request(work, done) {
  const mine = ++visit2;
  fields.disabled = save.disabled = discard.disabled = true;
  message2.textContent = "";
  try {
    const view2 = await work();
    if (mine !== visit2) return;
    show5(view2);
    state3.textContent = done;
  } catch (error) {
    if (mine !== visit2) return;
    touch();
    message2.textContent = explain(error);
  }
  fields.disabled = discard.disabled = false;
}
async function load() {
  if (!changed()) await request(() => ask("/settings"), "");
}
form3.addEventListener("submit", (event) => {
  event.preventDefault();
  void request(() => ask("/settings", "PATCH", { changes: changes() }), "Saved.");
});
discard.addEventListener("click", () => void request(() => ask("/settings"), ""));
addEventListener("beforeunload", (event) => {
  if (changed()) event.preventDefault();
});

// tree.ts
var POLL_MS = 1e3;
var STEPS = {
  reading: "reading the content",
  summarizing: "summing up the content",
  writing: "Claude is writing",
  saving: "saving"
};
var picker = find("#trees");
var form4 = find("#tree");
var fields2 = find("#fields");
var sharesBox = find("#shares");
var reviewed = find("#reviewed");
var topicList = find("#topics");
var state4 = find("#state");
var message3 = find("#message");
var save2 = find("#save");
var discard2 = find("#discard");
var retry2 = find("#retry");
var view;
var tree;
var changed2 = false;
var visit3 = 0;
var open2 = /* @__PURE__ */ new Set();
var address = () => `/trees/${encodeURIComponent(picker.value)}`;
function button2(text2, label, onclick) {
  return element("button", { type: "button", textContent: text2, ariaLabel: label, onclick });
}
function field(input3, label, put, problem2) {
  const check3 = () => input3.setCustomValidity(problem2(input3.value));
  input3.ariaLabel = label;
  input3.addEventListener("input", () => {
    put(input3.value);
    check3();
    touch2();
  });
  check3();
  return input3;
}
var blank = (value) => value.trim() ? "" : "Write something here.";
var share = (value) => Number(value) > 0 && Number(value) <= 100 ? "" : "Must be more than 0 and at most 100.";
var line3 = (value) => Number.isInteger(Number(value)) && Number(value) > 0 ? "" : "Must be a line number.";
function number(value, label, put, problem2 = share) {
  const input3 = element("input", { type: "number", step: "any", value: String(value ?? "") });
  return field(input3, label, (text2) => put(Number(text2)), problem2);
}
function touch2(isChanged = true) {
  changed2 = isChanged;
  form4.classList.toggle("changed", changed2);
  save2.disabled = discard2.disabled = !changed2;
  for (const again of topicList.querySelectorAll(".again")) {
    again.disabled = changed2;
    again.title = changed2 ? "Save or discard your changes first." : "";
  }
  state4.textContent = changed2 ? "Not saved yet. Saving updates the points." : "";
}
var depth = (topics) => topics.length ? 1 + Math.max(...topics.map((topic) => depth(topic.subtopics))) : 0;
var branch = (topic) => [topic, ...topic.subtopics.flatMap(branch)];
function showShares() {
  const levels = depth(tree.topics);
  const total = element("span");
  const inputs = Array.from(
    { length: levels },
    (_, index) => number(tree.level_shares?.[index] ?? view.shares[index], `Points of level ${index + 1}`, () => {
      tree.level_shares = inputs.map((input3) => Number(input3.value));
      add2();
    })
  );
  const add2 = () => {
    const sum = inputs.reduce((all, input3) => all + Number(input3.value), 0);
    total.textContent = `Total ${Number(sum.toFixed(6))}${Math.abs(sum - 100) < 1e-9 ? "" : ", must be 100"}`;
  };
  add2();
  sharesBox.replaceChildren(
    ...inputs.map((input3, index) => element("label", {}, `Level ${index + 1} `, input3)),
    total
  );
}
function showClaim(topic, claim) {
  const { id, source } = claim;
  const text2 = element("textarea", { value: claim.text, rows: 2 });
  const difficulty = element(
    "select",
    { ariaLabel: `Difficulty of ${id}` },
    ...["easy", "medium", "hard"].map((name) => element("option", {}, name))
  );
  difficulty.value = claim.difficulty;
  difficulty.onchange = () => {
    claim.difficulty = difficulty.value;
    touch2();
  };
  const place2 = () => {
    claim.source = {
      file: file.value,
      first_line: Number(first.value),
      last_line: Number(last2.value)
    };
  };
  const file = field(element("input", { value: source.file }), `File of ${id}`, place2, blank);
  const first = number(source.first_line, `First line of ${id}`, place2, line3);
  const last2 = number(source.last_line, `Last line of ${id}`, place2, line3);
  return element(
    "li",
    {},
    field(text2, `Claim ${id}`, (value) => claim.text = value, blank),
    element(
      "div",
      { className: "row" },
      element("span", { className: "id" }, id),
      difficulty,
      file,
      "lines",
      first,
      "to",
      last2,
      button2("Remove", `Remove claim ${id}`, () => {
        topic.claims = topic.claims.filter((other) => other !== claim);
        redraw();
      })
    )
  );
}
function addClaim(topic) {
  const used = new Set(tree.topics.flatMap(branch).flatMap((other) => other.claims.map(({ id: id2 }) => id2)));
  let count = 1;
  while (used.has(`${topic.id}-c${count}`)) count += 1;
  const near = topic.claims.at(-1)?.source ?? { file: "", first_line: 1, last_line: 1 };
  const id = `${topic.id}-c${count}`;
  topic.claims.push({ id, text: "", source: { ...near }, difficulty: "medium" });
  redraw();
  topicList.querySelector(`[aria-label="Claim ${id}"]`)?.focus();
}
function showTopic(topic, siblings) {
  const { id } = topic;
  const name = element("span", {}, topic.title);
  const points = view.weights[id];
  const title = element("input", { value: topic.title });
  const rename = (value) => {
    topic.title = value;
    name.textContent = value;
  };
  const controls = [
    element("label", { className: "title" }, "Title ", field(title, `Title of ${id}`, rename, blank))
  ];
  if (topic.importance !== void 0) {
    const importance = number(topic.importance, `Importance of ${id}`, (value) => topic.importance = value);
    controls.push(element("label", {}, "Importance ", importance));
  }
  const again = button2("Write again with Claude", `Write topic ${id} again with Claude`, () => void regenerate(topic));
  again.classList.add("again");
  const remove = button2("Remove topic", `Remove topic ${id}`, () => {
    if (topic.subtopics.length && !confirm(`Remove topic ${id} with all topics below it?`)) return;
    const before = depth(tree.topics);
    siblings.splice(siblings.indexOf(topic), 1);
    const levels = depth(tree.topics);
    if (levels !== before) {
      const left = (tree.level_shares ?? view.shares).slice(0, levels);
      tree.level_shares = view.default_shares[levels] ?? left;
    }
    redraw();
  });
  const details = element(
    "details",
    { open: open2.has(id) },
    element(
      "summary",
      {},
      element("span", { className: "id" }, id),
      name,
      element("span", { className: "points" }, points === void 0 ? "" : `${points.toFixed(1)} points`),
      element("span", { className: "count" }, `${topic.claims.length} claims`)
    ),
    element("div", { className: "row" }, ...controls, again, remove),
    element("ol", {}, ...topic.claims.map((claim) => showClaim(topic, claim))),
    button2("Add a claim", `Add a claim to ${id}`, () => addClaim(topic))
  );
  details.ontoggle = () => details.open ? open2.add(id) : open2.delete(id);
  const below = topic.subtopics.map((subtopic) => showTopic(subtopic, topic.subtopics));
  return element("li", {}, details, ...below.length ? [element("ul", {}, ...below)] : []);
}
function draw() {
  showShares();
  reviewed.checked = !tree.needs_review;
  topicList.replaceChildren(...tree.topics.map((topic) => showTopic(topic, tree.topics)));
}
function redraw() {
  draw();
  touch2();
}
function show6(now) {
  view = now;
  tree = structuredClone(now.tree);
  draw();
  touch2(false);
  const problems = view.problems.map((problem2) => `
  ${problem2}`).join("");
  message3.textContent = problems && `This topic tree breaks some rules. Correct these first:${problems}`;
}
async function load2(written) {
  const mine = ++visit3;
  fields2.disabled = true;
  retry2.hidden = true;
  message3.textContent = "";
  touch2(false);
  try {
    const latest = await ask(`${address()}/regeneration`);
    const now = await ask(address());
    if (mine !== visit3) return;
    show6(now);
    form4.hidden = false;
    if (latest && latest.step in STEPS) {
      void follow2(latest);
      return;
    }
    fields2.disabled = false;
    if (latest?.error) {
      message3.textContent = `Topic ${latest.topic} was not written again: ${latest.error}`;
    } else if (written && !latest) {
      message3.textContent = `The app was stopped meanwhile, so topic ${written} may be as it was.`;
    } else if (written) {
      state4.textContent = `Topic ${written} is written again.`;
    }
  } catch (error) {
    if (mine !== visit3) return;
    form4.hidden = true;
    message3.textContent = explain(error);
    retry2.hidden = false;
  }
}
async function follow2(begun) {
  const mine = visit3;
  let now = begun;
  fields2.disabled = true;
  while (now && now.step in STEPS) {
    state4.textContent = `Topic ${begun.topic} is written again: ${STEPS[now.step]}. This can take minutes.`;
    await new Promise((resolve) => setTimeout(resolve, POLL_MS));
    if (mine !== visit3) return;
    try {
      now = await ask(`${address()}/regeneration`);
    } catch {
    }
    if (mine !== visit3) return;
  }
  await load2(begun.topic);
}
async function locked(work) {
  fields2.disabled = picker.disabled = save2.disabled = discard2.disabled = true;
  message3.textContent = "";
  try {
    await work();
  } catch (error) {
    message3.textContent = explain(error);
  }
  fields2.disabled = picker.disabled = false;
  save2.disabled = discard2.disabled = !changed2;
}
async function regenerate(topic) {
  const question2 = `Have Claude write topic ${topic.id} again? It gets new claims, and new topics below it. This uses your Claude plan. The tree as it is now is kept in the folder topic_versions.`;
  if (!confirm(question2)) return;
  let begun;
  await locked(async () => {
    const wanted = { version: view.version, topic: topic.id };
    begun = await ask(`${address()}/regeneration`, "POST", wanted);
  });
  if (begun) await follow2(begun);
}
form4.addEventListener("submit", (event) => {
  event.preventDefault();
  const wrong = form4.querySelector("input:invalid, textarea:invalid");
  if (wrong) {
    wrong.closest("details")?.setAttribute("open", "");
    wrong.reportValidity();
    return;
  }
  void locked(async () => {
    show6(await ask(address(), "PUT", { version: view.version, tree }));
    state4.textContent = "Saved.";
  });
});
reviewed.addEventListener("change", () => {
  tree.needs_review = !reviewed.checked;
  touch2();
});
discard2.addEventListener("click", () => void load2());
retry2.addEventListener("click", () => void (shown3 ? load2() : start4()));
var shown3 = "";
picker.addEventListener("change", () => {
  if (changed2 && !confirm("Leave this topic tree without saving your changes?")) {
    picker.value = shown3;
    return;
  }
  shown3 = picker.value;
  open2.clear();
  void load2();
});
addEventListener("beforeunload", (event) => {
  if (changed2) event.preventDefault();
});
async function start4() {
  retry2.hidden = true;
  message3.textContent = "";
  try {
    const names = await ask("/trees");
    picker.replaceChildren(...names.map((name) => element("option", {}, name)));
    find("#none").hidden = names.length > 0;
    find("#pick").hidden = names.length === 0;
    shown3 = picker.value;
    if (names.length) await load2();
  } catch (error) {
    message3.textContent = explain(error);
    retry2.hidden = false;
  }
}

// app.ts
var RECONNECT_MS = 2e3;
var status2 = find("#status");
var pages = document.querySelectorAll("[data-page]");
var links = document.querySelectorAll("nav a");
function showPage() {
  const names = Array.from(pages, (page2) => page2.dataset.page);
  const wanted = location.hash.slice(1);
  const name = names.includes(wanted) ? wanted : names[0];
  for (const page2 of pages) page2.hidden = page2.dataset.page !== name;
  for (const link of links) link.ariaCurrent = link.hash === `#${name}` ? "page" : null;
}
function show7(text2, connected3) {
  status2.textContent = text2;
  status2.classList.toggle("connected", connected3);
}
function connect() {
  const socket2 = new WebSocket(`ws://${location.host}/ws`);
  socket2.onmessage = (event) => {
    const message4 = JSON.parse(event.data);
    if (message4.type === "hello") {
      show7(`Connected (version ${message4.version})`, true);
      connected2(socket2);
      void load();
    } else {
      receive(message4);
    }
  };
  socket2.onclose = () => {
    show7("Not connected. Start the app again with: interviewer serve", false);
    disconnected2();
    setTimeout(connect, RECONNECT_MS);
  };
}
addEventListener("hashchange", showPage);
showPage();
connect();
void start4();
