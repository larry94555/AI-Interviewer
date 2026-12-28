// The topic tree page: shows a tree, changes it, and has Claude write a topic of it again.
// The server checks every change and works out the points. src/interviewer/tree.py and tree_edit.py
// say what each part of a tree is for.

// Lines may be missing after a change by hand in the file: the server names it as a problem.
type Source = { file: string; first_line?: number; last_line?: number };
type Claim = { id: string; text: string; source: Source; difficulty: string };
type Topic = {
  id: string;
  title: string;
  claims: Claim[];
  subtopics: Topic[];
  importance?: number; // of main topics only
};
type Tree = { topics: Topic[]; level_shares?: number[] | null; needs_review: boolean };
type View = {
  version: string;
  tree: Tree;
  problems: string[];
  weights: Record<string, number>;
  shares: number[];
};
type Regeneration = { topic: string; step: string; error: string | null };

const POLL_MS = 1000;
const STEPS: Record<string, string> = {
  reading: "reading the content",
  summarizing: "summing up the content",
  writing: "Claude is writing",
  saving: "saving",
};

const find = <E extends HTMLElement>(selector: string) => document.querySelector<E>(selector)!;
const picker = find<HTMLSelectElement>("#trees");
const form = find<HTMLFormElement>("#tree");
const fields = find<HTMLFieldSetElement>("#fields");
const sharesBox = find("#shares");
const reviewed = find<HTMLInputElement>("#reviewed");
const topicList = find("#topics");
const state = find("#state");
const message = find("#message");
const save = find<HTMLButtonElement>("#save");
const discard = find<HTMLButtonElement>("#discard");
const retry = find<HTMLButtonElement>("#retry");

let view: View; // as the server has it
let tree: Tree; // with the changes made here
let changed = false;
let visit = 0; // goes up when a tree is loaded, so that what still runs for the one before stops
const open = new Set<string>(); // the ids of the topics whose claims are shown

class Refused extends Error {}

async function ask<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const response = await fetch(`/api/trees${path}`, { method, body: JSON.stringify(body) });
  if (response.ok) return (await response.json()) as T;
  const answer = (await response.json().catch(() => ({}))) as { error?: string };
  throw new Refused(answer.error ?? "Something went wrong in the app. Its log says more.");
}

const address = () => `/${encodeURIComponent(picker.value)}`;

function explain(error: unknown): string {
  if (error instanceof Refused) return error.message;
  console.error(error);
  return "The app does not answer. Is it still running?";
}

/** Text is only ever set as text, never as HTML: it comes from Claude and from the content. */
function element<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  properties: Partial<HTMLElementTagNameMap[K]> = {},
  ...children: (Node | string)[]
): HTMLElementTagNameMap[K] {
  const made = Object.assign(document.createElement(tag), properties);
  made.append(...children);
  return made;
}

function button(text: string, label: string, onclick: () => void): HTMLButtonElement {
  return element("button", { type: "button", textContent: text, ariaLabel: label, onclick });
}

/** A field that is wrong while `problem` gives a text. */
function field<E extends HTMLInputElement | HTMLTextAreaElement>(
  input: E,
  label: string,
  put: (value: string) => void,
  problem: (value: string) => string,
): E {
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

const blank = (value: string) => (value.trim() ? "" : "Write something here.");
const share = (value: string) =>
  Number(value) > 0 && Number(value) <= 100 ? "" : "Must be more than 0 and at most 100.";
const line = (value: string) =>
  Number.isInteger(Number(value)) && Number(value) > 0 ? "" : "Must be a line number.";

function number(
  value: number | undefined,
  label: string,
  put: (value: number) => void,
  problem: (value: string) => string = share,
): HTMLInputElement {
  const input = element("input", { type: "number", step: "any", value: String(value ?? "") });
  return field(input, label, (text) => put(Number(text)), problem);
}

function touch(isChanged = true): void {
  changed = isChanged;
  form.classList.toggle("changed", changed);
  save.disabled = discard.disabled = !changed;
  for (const again of topicList.querySelectorAll<HTMLButtonElement>(".again")) {
    again.disabled = changed;
    again.title = changed ? "Save or discard your changes first." : "";
  }
  state.textContent = changed ? "Not saved yet. Saving updates the points." : "";
}

const depth = (topics: Topic[]): number =>
  topics.length ? 1 + Math.max(...topics.map((topic) => depth(topic.subtopics))) : 0;
const branch = (topic: Topic): Topic[] => [topic, ...topic.subtopics.flatMap(branch)];

function showShares(): void {
  const levels = depth(tree.topics);
  if (levels !== depth(view.tree.topics) && tree.level_shares === view.tree.level_shares) {
    sharesBox.replaceChildren(
      "The number of levels has changed, so the app sets these when you save. You can change them then.",
    );
    return;
  }
  const total = element("span");
  const inputs = Array.from({ length: levels }, (_, index) =>
    number(tree.level_shares?.[index] ?? view.shares[index], `Points of level ${index + 1}`, () => {
      tree.level_shares = inputs.map((input) => Number(input.value));
      add();
    }),
  );
  const add = () => {
    const sum = inputs.reduce((all, input) => all + Number(input.value), 0);
    total.textContent = `Total ${Number(sum.toFixed(6))}${Math.abs(sum - 100) < 1e-9 ? "" : ", must be 100"}`;
  };
  add();
  sharesBox.replaceChildren(
    ...inputs.map((input, index) => element("label", {}, `Level ${index + 1} `, input)),
    total,
  );
}

function showClaim(topic: Topic, claim: Claim): HTMLElement {
  const { id, source } = claim;
  const text = element("textarea", { value: claim.text, rows: 2 });
  const difficulty = element(
    "select",
    { ariaLabel: `Difficulty of ${id}` },
    ...["easy", "medium", "hard"].map((name) => element("option", {}, name)),
  );
  difficulty.value = claim.difficulty;
  difficulty.onchange = () => {
    claim.difficulty = difficulty.value;
    touch();
  };
  // A new source each time, so that nothing stays of one that is not lines, such as a page.
  const place = () => {
    claim.source = {
      file: file.value,
      first_line: Number(first.value),
      last_line: Number(last.value),
    };
  };
  const file = field(element("input", { value: source.file }), `File of ${id}`, place, blank);
  const first = number(source.first_line, `First line of ${id}`, place, line);
  const last = number(source.last_line, `Last line of ${id}`, place, line);
  return element(
    "li",
    {},
    field(text, `Claim ${id}`, (value) => (claim.text = value), blank),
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
      }),
    ),
  );
}

function addClaim(topic: Topic): void {
  const used = new Set(tree.topics.flatMap(branch).flatMap((other) => other.claims.map(({ id }) => id)));
  let count = 1;
  while (used.has(`${topic.id}-c${count}`)) count += 1;
  const near = topic.claims.at(-1)?.source ?? { file: "", first_line: 1, last_line: 1 };
  const id = `${topic.id}-c${count}`;
  topic.claims.push({ id, text: "", source: { ...near }, difficulty: "medium" });
  redraw();
  topicList.querySelector<HTMLElement>(`[aria-label="Claim ${id}"]`)?.focus();
}

function showTopic(topic: Topic, siblings: Topic[]): HTMLElement {
  const { id } = topic;
  const name = element("span", {}, topic.title);
  const points = view.weights[id];
  const title = element("input", { value: topic.title });
  const rename = (value: string) => {
    topic.title = value;
    name.textContent = value;
  };
  const controls = [
    element("label", { className: "title" }, "Title ", field(title, `Title of ${id}`, rename, blank)),
  ];
  if (topic.importance !== undefined) {
    const importance = number(topic.importance, `Importance of ${id}`, (value) => (topic.importance = value));
    controls.push(element("label", {}, "Importance ", importance));
  }
  const again = button("Write again with Claude", `Write topic ${id} again with Claude`, () => void regenerate(topic));
  again.classList.add("again");
  const remove = button("Remove topic", `Remove topic ${id}`, () => {
    if (topic.subtopics.length && !confirm(`Remove topic ${id} with all topics below it?`)) return;
    const levels = depth(tree.topics);
    siblings.splice(siblings.indexOf(topic), 1);
    // The server proposes shares for the new number of levels if the saved ones come back.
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
      element("span", { className: "points" }, points === undefined ? "" : `${points.toFixed(1)} points`),
      element("span", { className: "count" }, `${topic.claims.length} claims`),
    ),
    element("div", { className: "row" }, ...controls, again, remove),
    element("ol", {}, ...topic.claims.map((claim) => showClaim(topic, claim))),
    button("Add a claim", `Add a claim to ${id}`, () => addClaim(topic)),
  );
  details.ontoggle = () => (details.open ? open.add(id) : open.delete(id));
  const below = topic.subtopics.map((subtopic) => showTopic(subtopic, topic.subtopics));
  return element("li", {}, details, ...(below.length ? [element("ul", {}, ...below)] : []));
}

function draw(): void {
  showShares();
  reviewed.checked = !tree.needs_review;
  topicList.replaceChildren(...tree.topics.map((topic) => showTopic(topic, tree.topics)));
}

function redraw(): void {
  draw();
  touch();
}

function show(now: View): void {
  view = now;
  tree = structuredClone(now.tree);
  draw();
  touch(false);
  const problems = view.problems.map((problem) => `\n  ${problem}`).join("");
  message.textContent = problems && `This topic tree breaks some rules. Correct these first:${problems}`;
}

/** Read the tree that is picked. `written`: the topic that Claude was followed for until now. */
async function load(written?: string): Promise<void> {
  const mine = ++visit;
  fields.disabled = true;
  retry.hidden = true;
  message.textContent = "";
  touch(false);
  try {
    // Before the tree: if Claude is done here, the tree that comes next has what it wrote.
    const latest = await ask<Regeneration | null>(`${address()}/regeneration`);
    const now = await ask<View>(address());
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

/** Wait until Claude is done. Nothing can be changed meanwhile: it would be lost at the end. */
async function follow(begun: Regeneration): Promise<void> {
  const mine = visit;
  let now: Regeneration | null = begun;
  fields.disabled = true;
  while (now && now.step in STEPS) {
    state.textContent = `Topic ${begun.topic} is written again: ${STEPS[now.step]}. This can take minutes.`;
    await new Promise((resolve) => setTimeout(resolve, POLL_MS));
    if (mine !== visit) return;
    try {
      now = await ask<Regeneration | null>(`${address()}/regeneration`);
    } catch {
      // The app does not answer, as the top of the page says too. It may come back.
    }
    if (mine !== visit) return;
  }
  await load(begun.topic);
}

/** Do this with everything locked, so that no change can be made that it does not know of. */
async function locked(work: () => Promise<void>): Promise<void> {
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

async function regenerate(topic: Topic): Promise<void> {
  const question =
    `Have Claude write topic ${topic.id} again? It gets new claims, and new topics below it. ` +
    "This uses your Claude plan. The tree as it is now is kept in the folder topic_versions.";
  if (!confirm(question)) return;
  let begun: Regeneration | undefined;
  await locked(async () => {
    const wanted = { version: view.version, topic: topic.id };
    begun = await ask<Regeneration>(`${address()}/regeneration`, "POST", wanted);
  });
  if (begun) await follow(begun);
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const wrong = form.querySelector<HTMLInputElement>("input:invalid, textarea:invalid");
  if (wrong) {
    // The browser can only point at a field that is shown.
    wrong.closest("details")?.setAttribute("open", "");
    wrong.reportValidity();
    return;
  }
  void locked(async () => {
    show(await ask<View>(address(), "PUT", { version: view.version, tree }));
    state.textContent = "Saved.";
  });
});

reviewed.addEventListener("change", () => {
  tree.needs_review = !reviewed.checked;
  touch();
});
discard.addEventListener("click", () => void load());
retry.addEventListener("click", () => void (shown ? load() : start()));

let shown = "";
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

export async function start(): Promise<void> {
  retry.hidden = true;
  message.textContent = "";
  try {
    const names = await ask<string[]>("");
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
