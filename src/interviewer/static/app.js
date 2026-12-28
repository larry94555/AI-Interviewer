// Built from web/*.ts by "npm run build": do not edit. Sources: 884866339468d19745a026929451259b97210eaa0d90f90218504e0525af493c

// tree.ts
var POLL_MS = 1e3;
var STEPS = {
  reading: "reading the content",
  summarizing: "summing up the content",
  writing: "Claude is writing",
  saving: "saving"
};
var find = (selector) => document.querySelector(selector);
var picker = find("#trees");
var form = find("#tree");
var fields = find("#fields");
var sharesBox = find("#shares");
var reviewed = find("#reviewed");
var topicList = find("#topics");
var state = find("#state");
var message = find("#message");
var save = find("#save");
var discard = find("#discard");
var retry = find("#retry");
var view;
var tree;
var changed = false;
var visit = 0;
var open = /* @__PURE__ */ new Set();
var Refused = class extends Error {
};
async function ask(path, method = "GET", body) {
  const response = await fetch(`/api/trees${path}`, { method, body: JSON.stringify(body) });
  if (response.ok) return await response.json();
  const answer = await response.json().catch(() => ({}));
  throw new Refused(answer.error ?? "Something went wrong in the app. Its log says more.");
}
var address = () => `/${encodeURIComponent(picker.value)}`;
function explain(error) {
  if (error instanceof Refused) return error.message;
  console.error(error);
  return "The app does not answer. Is it still running?";
}
function element(tag, properties = {}, ...children) {
  const made = Object.assign(document.createElement(tag), properties);
  made.append(...children);
  return made;
}
function button(text, label, onclick) {
  return element("button", { type: "button", textContent: text, ariaLabel: label, onclick });
}
function field(input, label, put, problem) {
  const check = () => input.setCustomValidity(problem(input.value));
  input.ariaLabel = label;
  input.addEventListener("input", () => {
    put(input.value);
    check();
    touch();
  });
  check();
  return input;
}
var blank = (value) => value.trim() ? "" : "Write something here.";
var share = (value) => Number(value) > 0 && Number(value) <= 100 ? "" : "Must be more than 0 and at most 100.";
var line = (value) => Number.isInteger(Number(value)) && Number(value) > 0 ? "" : "Must be a line number.";
function number(value, label, put, problem = share) {
  const input = element("input", { type: "number", step: "any", value: String(value ?? "") });
  return field(input, label, (text) => put(Number(text)), problem);
}
function touch(isChanged = true) {
  changed = isChanged;
  form.classList.toggle("changed", changed);
  save.disabled = discard.disabled = !changed;
  for (const again of topicList.querySelectorAll(".again")) {
    again.disabled = changed;
    again.title = changed ? "Save or discard your changes first." : "";
  }
  state.textContent = changed ? "Not saved yet. Saving updates the points." : "";
}
var depth = (topics) => topics.length ? 1 + Math.max(...topics.map((topic) => depth(topic.subtopics))) : 0;
var branch = (topic) => [topic, ...topic.subtopics.flatMap(branch)];
function showShares() {
  const levels = depth(tree.topics);
  if (levels !== depth(view.tree.topics) && tree.level_shares === view.tree.level_shares) {
    sharesBox.replaceChildren(
      "The number of levels has changed, so the app sets these when you save. You can change them then."
    );
    return;
  }
  const total = element("span");
  const inputs = Array.from(
    { length: levels },
    (_, index) => number(tree.level_shares?.[index] ?? view.shares[index], `Points of level ${index + 1}`, () => {
      tree.level_shares = inputs.map((input) => Number(input.value));
      add();
    })
  );
  const add = () => {
    const sum = inputs.reduce((all, input) => all + Number(input.value), 0);
    total.textContent = `Total ${Number(sum.toFixed(6))}${Math.abs(sum - 100) < 1e-9 ? "" : ", must be 100"}`;
  };
  add();
  sharesBox.replaceChildren(
    ...inputs.map((input, index) => element("label", {}, `Level ${index + 1} `, input)),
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
    touch();
  };
  const place = () => {
    claim.source = {
      file: file.value,
      first_line: Number(first.value),
      last_line: Number(last.value)
    };
  };
  const file = field(element("input", { value: source.file }), `File of ${id}`, place, blank);
  const first = number(source.first_line, `First line of ${id}`, place, line);
  const last = number(source.last_line, `Last line of ${id}`, place, line);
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
    const levels = depth(tree.topics);
    siblings.splice(siblings.indexOf(topic), 1);
    if (depth(tree.topics) !== levels) tree.level_shares = view.tree.level_shares;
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
  touch();
}
function show(now) {
  view = now;
  tree = structuredClone(now.tree);
  draw();
  touch(false);
  const problems = view.problems.map((problem) => `
  ${problem}`).join("");
  message.textContent = problems && `This topic tree breaks some rules. Correct these first:${problems}`;
}
async function load(written) {
  const mine = ++visit;
  fields.disabled = true;
  retry.hidden = true;
  message.textContent = "";
  touch(false);
  try {
    const latest = await ask(`${address()}/regeneration`);
    const now = await ask(address());
    if (mine !== visit) return;
    show(now);
    form.hidden = false;
    if (latest && latest.step in STEPS) {
      void follow(latest);
      return;
    }
    fields.disabled = false;
    if (latest?.error) {
      message.textContent = `Topic ${latest.topic} was not written again: ${latest.error}`;
    } else if (written && !latest) {
      message.textContent = `The app was stopped meanwhile, so topic ${written} may be as it was.`;
    } else if (written) {
      state.textContent = `Topic ${written} is written again.`;
    }
  } catch (error) {
    if (mine !== visit) return;
    form.hidden = true;
    message.textContent = explain(error);
    retry.hidden = false;
  }
}
async function follow(begun) {
  const mine = visit;
  let now = begun;
  fields.disabled = true;
  while (now && now.step in STEPS) {
    state.textContent = `Topic ${begun.topic} is written again: ${STEPS[now.step]}. This can take minutes.`;
    await new Promise((resolve) => setTimeout(resolve, POLL_MS));
    if (mine !== visit) return;
    try {
      now = await ask(`${address()}/regeneration`);
    } catch {
    }
    if (mine !== visit) return;
  }
  await load(begun.topic);
}
async function locked(work) {
  fields.disabled = picker.disabled = save.disabled = discard.disabled = true;
  message.textContent = "";
  try {
    await work();
  } catch (error) {
    message.textContent = explain(error);
  }
  fields.disabled = picker.disabled = false;
  save.disabled = discard.disabled = !changed;
}
async function regenerate(topic) {
  const question = `Have Claude write topic ${topic.id} again? It gets new claims, and new topics below it. This uses your Claude plan. The tree as it is now is kept in the folder topic_versions.`;
  if (!confirm(question)) return;
  let begun;
  await locked(async () => {
    const wanted = { version: view.version, topic: topic.id };
    begun = await ask(`${address()}/regeneration`, "POST", wanted);
  });
  if (begun) await follow(begun);
}
form.addEventListener("submit", (event) => {
  event.preventDefault();
  const wrong = form.querySelector("input:invalid, textarea:invalid");
  if (wrong) {
    wrong.closest("details")?.setAttribute("open", "");
    wrong.reportValidity();
    return;
  }
  void locked(async () => {
    show(await ask(address(), "PUT", { version: view.version, tree }));
    state.textContent = "Saved.";
  });
});
reviewed.addEventListener("change", () => {
  tree.needs_review = !reviewed.checked;
  touch();
});
discard.addEventListener("click", () => void load());
retry.addEventListener("click", () => void (shown ? load() : start()));
var shown = "";
picker.addEventListener("change", () => {
  if (changed && !confirm("Leave this topic tree without saving your changes?")) {
    picker.value = shown;
    return;
  }
  shown = picker.value;
  open.clear();
  void load();
});
addEventListener("beforeunload", (event) => {
  if (changed) event.preventDefault();
});
async function start() {
  retry.hidden = true;
  message.textContent = "";
  try {
    const names = await ask("");
    picker.replaceChildren(...names.map((name) => element("option", {}, name)));
    find("#none").hidden = names.length > 0;
    find("#pick").hidden = names.length === 0;
    shown = picker.value;
    if (names.length) await load();
  } catch (error) {
    message.textContent = explain(error);
    retry.hidden = false;
  }
}

// app.ts
var RECONNECT_MS = 2e3;
var status = document.querySelector("#status");
function show2(text, connected) {
  status.textContent = text;
  status.classList.toggle("connected", connected);
}
function connect() {
  const socket = new WebSocket(`ws://${location.host}/ws`);
  socket.onmessage = (event) => {
    const message2 = JSON.parse(event.data);
    if (message2.type === "hello") {
      show2(`Connected (version ${message2.version})`, true);
    } else if (message2.type === "error") {
      console.error(message2.message);
    }
  };
  socket.onclose = () => {
    show2("Not connected. Start the app again with: interviewer serve", false);
    setTimeout(connect, RECONNECT_MS);
  };
}
connect();
void start();
