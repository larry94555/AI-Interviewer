// Built from web/*.ts by "npm run build": do not edit. Sources: cd6cece8283076eec203b6ae903a1731ca91db75b0327509065e784f133f9a87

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
function inline(text, name) {
  const nodes = [];
  let bold = null;
  const add2 = (node) => bold ? bold.append(node) : nodes.push(node);
  let end = 0;
  const marks = /\\(.)|`([^`]*)`|\[((?:\\.|[^\]\\])*)\]\(([^)]*)\)|\*\*/g;
  for (const mark of text.matchAll(marks)) {
    add2(document.createTextNode(text.slice(end, mark.index)));
    end = mark.index + mark[0].length;
    const [, plain, code, label, target] = mark;
    if (plain !== void 0) add2(document.createTextNode(plain));
    else if (code !== void 0) add2(element("code", {}, code));
    else if (label !== void 0) {
      const turn = target.split("#")[1];
      const href = `/api/interviews/${encodeURIComponent(name)}/transcript${turn ? `#${turn}` : ""}`;
      add2(element("a", { href, target: "_blank" }, ...inline(label, name)));
    } else if (bold) bold = null;
    else nodes.push(bold = element("strong"));
  }
  add2(document.createTextNode(text.slice(end)));
  return nodes;
}
function table(lines, name) {
  const [head, , ...rows] = lines.map((line2) => line2.slice(2, -2).split(" | "));
  const row = (tag, cells) => element("tr", {}, ...cells.map((cell) => element(tag, {}, ...inline(cell, name))));
  return element(
    "table",
    {},
    element("thead", {}, row("th", head)),
    element("tbody", {}, ...rows.map((cells) => row("td", cells)))
  );
}
function block(text, name) {
  const lines = text.split("\n");
  if (text.startsWith("# ")) return element("h3", {}, ...inline(text.slice(2), name));
  if (text.startsWith("## ")) return element("h4", {}, ...inline(text.slice(3), name));
  if (text.startsWith("```")) return element("pre", {}, element("code", {}, lines.slice(1, -1).join("\n")));
  if (text.startsWith("| ")) return table(lines, name);
  if (text.startsWith("- ")) {
    return element("ul", {}, ...lines.map((line2) => element("li", {}, ...inline(line2.slice(2), name))));
  }
  return element("p", {}, ...inline(text, name));
}
async function goOn(name, button2) {
  button2.disabled = true;
  try {
    await ask(`/interviews/${encodeURIComponent(name)}/grading`, "POST");
    await refresh();
  } catch (error) {
    if (name === interviews.value) message.textContent = explain(error);
  }
  button2.disabled = false;
}
function howFar(name, { folder, state: state4, error }) {
  if (state4 in WORKING) return [element("p", {}, WORKING[state4])];
  if (state4 === "not over") {
    return [
      element("p", {}, "This interview is not over. If the app stopped during it, confirm with this command that it is over. Then it can be graded here:"),
      element("pre", {}, element("code", {}, `interviewer end "${folder}"`))
    ];
  }
  if (state4 === "rejected") {
    return [
      element("p", {}, "The scores are provisional, because grades were rejected. The report says which, under Checks."),
      element("p", { className: "problem" }, error ?? ""),
      element("p", {}, "To have the whole interview graded anew, move the files ", element("code", {}, "scoring_inputs.jsonl"), " and ", element("code", {}, "grading.json"), " out of this folder. Then a button for it appears here, which uses your Claude plan for all grades:"),
      element("pre", {}, element("code", {}, folder))
    ];
  }
  if (!(state4 in OPEN)) return [];
  const [text, action] = OPEN[state4];
  const button2 = element("button", { type: "button" }, action);
  button2.addEventListener("click", () => void goOn(name, button2));
  return [
    element("p", {}, text),
    ...error ? [element("p", { className: "problem" }, error)] : [],
    element("p", {}, button2, " If grades are missing, Claude gives them, which uses your Claude plan.")
  ];
}
function show(name, view2) {
  const now = [JSON.stringify([name, view2.folder, view2.state, view2.error]), JSON.stringify([name, view2.report])];
  if (now[0] !== shown[0]) progress.replaceChildren(...howFar(name, view2));
  if (now[1] !== shown[1]) {
    const blocks = view2.report?.trim().split("\n\n").map((text) => block(text, name));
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

// chat.ts
var TYPING_MS = 5e3;
var begin = find("#begin");
var contents = find("#contents");
var start = find("#start");
var turns = find("#turns");
var form = find("#chat");
var input = find("#answer");
var send = find("#send");
var retry = find("#retry-turn");
var finish = find("#finish");
var status = find("#chat-state");
var socket = null;
var state = "idle";
var speech = null;
var question = 0;
var timeUp = 0;
var grace = 0;
var told = 0;
function change(work) {
  const atEnd = turns.scrollHeight - turns.scrollTop - turns.clientHeight < 40;
  work();
  if (atEnd) turns.scrollTop = turns.scrollHeight;
}
function add(who, name, text) {
  const said = element("p", {}, text);
  change(() => turns.append(element("div", { className: `turn ${who}` }, element("h3", {}, name), said)));
  return said;
}
var tell = (message4) => socket?.send(JSON.stringify(message4));
function show2(now, what = "") {
  state = now;
  if (state === "idle" || state === "busy") {
    speech?.previousElementSibling.append(" (interrupted)");
    speech = null;
  }
  begin.hidden = state !== "idle";
  form.hidden = state === "idle";
  start.disabled = !socket || !contents.value;
  send.disabled = state !== "listening";
  retry.hidden = state !== "failed";
  status.textContent = what;
}
function timeLeft() {
  const seconds = Math.ceil((timeUp - Date.now()) / 1e3);
  if (seconds <= 0) {
    return `The time is up. Send your last answer within ${Math.max(0, seconds + grace)} seconds.`;
  }
  const minutes = Math.ceil(seconds / 60);
  return `About ${minutes} ${minutes === 1 ? "minute" : "minutes"} left.`;
}
function typing() {
  if (state !== "listening" || !input.value.trim() || Date.now() - told < TYPING_MS) return;
  told = Date.now();
  tell({ type: "typing", question });
}
function tick() {
  typing();
  if (state === "listening" && status.textContent !== timeLeft()) status.textContent = timeLeft();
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
  start.disabled = !socket || !contents.value;
}
function connected(now) {
  socket = now;
}
function disconnected() {
  socket = null;
  if (state !== "idle") {
    add("problem-note", "App", "The connection to the app was lost, so the interview is over. What was said until then is saved.");
  }
  show2("idle");
}
function receive(message4) {
  if (message4.type === "state") {
    if (message4.state === "listening") {
      question = message4.question;
      timeUp = Date.now() + message4.seconds_left * 1e3;
      grace = message4.grace_seconds;
      show2("listening", timeLeft());
      told = 0;
      typing();
    } else {
      show2(message4.state, message4.state === "busy" ? "Claude is thinking\u2026" : "");
    }
    if (message4.state === "idle") void loadContents();
  } else if (message4.type === "text") {
    speech ??= add("claude", "Interviewer", "");
    change(() => speech.append(message4.text));
  } else if (message4.type === "end") {
    speech = null;
  } else if (message4.type === "note") {
    const said = add("note", "App", message4.message);
    if (message4.interview) {
      const link = element("a", { href: "#results-page" }, "Results");
      change(() => said.append(". Claude grades it now, and its report opens here in a few minutes: see the page ", link, "."));
      follow(message4.interview);
    }
  } else if (message4.type === "error") {
    add("problem-note", "App", message4.message);
  }
}
begin.addEventListener("submit", (event) => {
  event.preventDefault();
  if (!socket || state !== "idle" || !contents.value) return;
  turns.replaceChildren();
  follow("");
  tell({ type: "start", content: contents.value });
  show2("busy", "The interview starts\u2026");
  input.value = "";
  input.focus();
});
form.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = input.value.trim();
  if (!text || state !== "listening") return;
  add("you", "You", text);
  turns.scrollTop = turns.scrollHeight;
  tell({ type: "answer", text, question });
  show2("busy", "Claude is thinking\u2026");
  input.value = "";
  input.focus();
});
retry.addEventListener("click", () => {
  tell({ type: "retry" });
  show2("busy", "Trying again\u2026");
});
finish.addEventListener("click", () => {
  if (confirm("End the interview now? You cannot go on with it later.")) tell({ type: "finish" });
});
input.addEventListener("input", typing);
setInterval(tick, TYPING_MS);
input.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
  event.preventDefault();
  form.requestSubmit();
});
addEventListener("beforeunload", (event) => {
  if (state !== "idle") event.preventDefault();
});

// settings.ts
var form2 = find("#settings");
var fields = find("#settings-fields");
var waiting = find("#waiting");
var message2 = find("#settings-message");
var state2 = find("#settings-state");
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
  state2.textContent = changed() ? "Not saved yet." : "";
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
function show3(view2) {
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
  waiting.hidden = view2.waiting.length === 0;
  waiting.textContent = `The running app still uses the old value of ${view2.waiting.join(", ")}. To use the new one, press Ctrl+C in the console and start interviewer serve again. Other commands use it at once, when run in the same folder.`;
  touch();
}
async function request(work, done) {
  const mine = ++visit2;
  fields.disabled = save.disabled = discard.disabled = true;
  message2.textContent = "";
  try {
    const view2 = await work();
    if (mine !== visit2) return;
    show3(view2);
    state2.textContent = done;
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
form2.addEventListener("submit", (event) => {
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
var form3 = find("#tree");
var fields2 = find("#fields");
var sharesBox = find("#shares");
var reviewed = find("#reviewed");
var topicList = find("#topics");
var state3 = find("#state");
var message3 = find("#message");
var save2 = find("#save");
var discard2 = find("#discard");
var retry2 = find("#retry");
var view;
var tree;
var changed2 = false;
var visit3 = 0;
var open = /* @__PURE__ */ new Set();
var address = () => `/trees/${encodeURIComponent(picker.value)}`;
function button(text, label, onclick) {
  return element("button", { type: "button", textContent: text, ariaLabel: label, onclick });
}
function field(input2, label, put, problem) {
  const check = () => input2.setCustomValidity(problem(input2.value));
  input2.ariaLabel = label;
  input2.addEventListener("input", () => {
    put(input2.value);
    check();
    touch2();
  });
  check();
  return input2;
}
var blank = (value) => value.trim() ? "" : "Write something here.";
var share = (value) => Number(value) > 0 && Number(value) <= 100 ? "" : "Must be more than 0 and at most 100.";
var line = (value) => Number.isInteger(Number(value)) && Number(value) > 0 ? "" : "Must be a line number.";
function number(value, label, put, problem = share) {
  const input2 = element("input", { type: "number", step: "any", value: String(value ?? "") });
  return field(input2, label, (text) => put(Number(text)), problem);
}
function touch2(isChanged = true) {
  changed2 = isChanged;
  form3.classList.toggle("changed", changed2);
  save2.disabled = discard2.disabled = !changed2;
  for (const again of topicList.querySelectorAll(".again")) {
    again.disabled = changed2;
    again.title = changed2 ? "Save or discard your changes first." : "";
  }
  state3.textContent = changed2 ? "Not saved yet. Saving updates the points." : "";
}
var depth = (topics) => topics.length ? 1 + Math.max(...topics.map((topic) => depth(topic.subtopics))) : 0;
var branch = (topic) => [topic, ...topic.subtopics.flatMap(branch)];
function showShares() {
  const levels = depth(tree.topics);
  const total = element("span");
  const inputs = Array.from(
    { length: levels },
    (_, index) => number(tree.level_shares?.[index] ?? view.shares[index], `Points of level ${index + 1}`, () => {
      tree.level_shares = inputs.map((input2) => Number(input2.value));
      add2();
    })
  );
  const add2 = () => {
    const sum = inputs.reduce((all, input2) => all + Number(input2.value), 0);
    total.textContent = `Total ${Number(sum.toFixed(6))}${Math.abs(sum - 100) < 1e-9 ? "" : ", must be 100"}`;
  };
  add2();
  sharesBox.replaceChildren(
    ...inputs.map((input2, index) => element("label", {}, `Level ${index + 1} `, input2)),
    total
  );
}
function showClaim(topic, claim) {
  const { id, source } = claim;
  const text = element("textarea", { value: claim.text, rows: 2 });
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
      last_line: Number(last.value)
    };
  };
  const file = field(element("input", { value: source.file }), `File of ${id}`, place2, blank);
  const first = number(source.first_line, `First line of ${id}`, place2, line);
  const last = number(source.last_line, `Last line of ${id}`, place2, line);
  return element(
    "li",
    {},
    field(text, `Claim ${id}`, (value) => claim.text = value, blank),
    element(
      "div",
      { className: "row" },
      element("span", { className: "id" }, id),
      difficulty,
      file,
      "lines",
      first,
      "to",
      last,
      button("Remove", `Remove claim ${id}`, () => {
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
  const again = button("Write again with Claude", `Write topic ${id} again with Claude`, () => void regenerate(topic));
  again.classList.add("again");
  const remove = button("Remove topic", `Remove topic ${id}`, () => {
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
    { open: open.has(id) },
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
    button("Add a claim", `Add a claim to ${id}`, () => addClaim(topic))
  );
  details.ontoggle = () => details.open ? open.add(id) : open.delete(id);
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
function show4(now) {
  view = now;
  tree = structuredClone(now.tree);
  draw();
  touch2(false);
  const problems = view.problems.map((problem) => `
  ${problem}`).join("");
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
    show4(now);
    form3.hidden = false;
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
      state3.textContent = `Topic ${written} is written again.`;
    }
  } catch (error) {
    if (mine !== visit3) return;
    form3.hidden = true;
    message3.textContent = explain(error);
    retry2.hidden = false;
  }
}
async function follow2(begun) {
  const mine = visit3;
  let now = begun;
  fields2.disabled = true;
  while (now && now.step in STEPS) {
    state3.textContent = `Topic ${begun.topic} is written again: ${STEPS[now.step]}. This can take minutes.`;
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
form3.addEventListener("submit", (event) => {
  event.preventDefault();
  const wrong = form3.querySelector("input:invalid, textarea:invalid");
  if (wrong) {
    wrong.closest("details")?.setAttribute("open", "");
    wrong.reportValidity();
    return;
  }
  void locked(async () => {
    show4(await ask(address(), "PUT", { version: view.version, tree }));
    state3.textContent = "Saved.";
  });
});
reviewed.addEventListener("change", () => {
  tree.needs_review = !reviewed.checked;
  touch2();
});
discard2.addEventListener("click", () => void load2());
retry2.addEventListener("click", () => void (shown3 ? load2() : start2()));
var shown3 = "";
picker.addEventListener("change", () => {
  if (changed2 && !confirm("Leave this topic tree without saving your changes?")) {
    picker.value = shown3;
    return;
  }
  shown3 = picker.value;
  open.clear();
  void load2();
});
addEventListener("beforeunload", (event) => {
  if (changed2) event.preventDefault();
});
async function start2() {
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
function show5(text, connected2) {
  status2.textContent = text;
  status2.classList.toggle("connected", connected2);
}
function connect() {
  const socket2 = new WebSocket(`ws://${location.host}/ws`);
  socket2.onmessage = (event) => {
    const message4 = JSON.parse(event.data);
    if (message4.type === "hello") {
      show5(`Connected (version ${message4.version})`, true);
      connected(socket2);
      void load();
    } else {
      receive(message4);
    }
  };
  socket2.onclose = () => {
    show5("Not connected. Start the app again with: interviewer serve", false);
    disconnected();
    setTimeout(connect, RECONNECT_MS);
  };
}
addEventListener("hashchange", showPage);
showPage();
connect();
void start2();
