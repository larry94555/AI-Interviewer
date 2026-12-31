// The results page. It shows how far an interview is, and its report.md, which
// src/interviewer/report.py writes.
import { ask, explain } from "./api";
import { element, find } from "./dom";

// The states of src/interviewer/results.py. The first four: the app works on it.
type State =
  | "waiting"
  | "grading"
  | "scoring"
  | "regrading"
  | "not over"
  | "incomplete"
  | "not graded"
  | "grading failed"
  | "scoring failed"
  | "no scores"
  | "provisional"
  | "rejected"
  | "leaks unchecked"
  | "done";
type View = { folder: string; state: State; error: string | null; report: string | null }; // null: not written yet

const MINUTES = "This takes a few minutes. You can leave this page, but the app must go on running.";
const WORKING: Partial<Record<State, string>> = {
  waiting: "It will be graded once another interview is done.",
  grading: `Claude is giving the final grades. ${MINUTES}`,
  scoring: "The app is checking the grades and working out the scores.",
  regrading: `Claude is giving those grades again that did not pass the checks. ${MINUTES}`,
};
/** What is not done, and the name of the button that goes on with it. */
const OPEN: Partial<Record<State, [string, string]>> = {
  incomplete: [
    "This interview is not graded, because the last thing said could not be saved. An answer that is missing is not graded, so the scores can be wrong. The report will say so too.",
    "Grade it as it is",
  ],
  "not graded": ["This interview is not graded yet.", "Grade it now"],
  "grading failed": ["Grading failed: it is not finished. The grades so far are saved.", "Go on with the grading"],
  "scoring failed": ["Scoring failed: the grades are saved, but there are no scores of them yet.", "Try again"],
  "no scores": ["There are no scores. The report says why. Once that is mended, try again.", "Try again"],
  provisional: ["The scores are provisional. The report says why, under Checks.", "Try to complete them"],
  "leaks unchecked": [
    "The scores are final, but the check whether the interviewer gave answers away is missing.",
    "Make that check",
  ],
};

const REFRESH_MS = 3000;

const page = find("[data-page=results-page]");
const chat = find("[data-page=chat-page]");
const interviews = find<HTMLSelectElement>("#interviews");
const progress = find("#grading");
const place = find("#report");
const message = find("#results-message");

let awaited = ""; // the interview that has just ended, until the app is done with it
let owner = ""; // the interview that the report shown is of
let shown: string[] = []; // what is shown, to change the page only for something new
let visit = 0; // goes up with each question to the app, so that only the last answer is shown

/** The marks of the report inside a line: \*, `code`, [text](place) and **bold**. */
function inline(text: string, name: string): Node[] {
  const nodes: Node[] = [];
  let bold: HTMLElement | null = null;
  const add = (node: Node) => (bold ? bold.append(node) : nodes.push(node));
  let end = 0;
  const marks = /\\(.)|`([^`]*)`|\[((?:\\.|[^\]\\])*)\]\(([^)]*)\)|\*\*/g;
  for (const mark of text.matchAll(marks)) {
    add(document.createTextNode(text.slice(end, mark.index)));
    end = mark.index + mark[0].length;
    const [, plain, code, label, target] = mark;
    if (plain !== undefined) add(document.createTextNode(plain));
    else if (code !== undefined) add(element("code", {}, code));
    else if (label !== undefined) {
      const turn = target!.split("#")[1]; // the report only links to the transcript beside it
      const href = `/api/interviews/${encodeURIComponent(name)}/transcript${turn ? `#${turn}` : ""}`;
      add(element("a", { href, target: "_blank" }, ...inline(label, name)));
    } else if (bold) bold = null;
    else nodes.push((bold = element("strong")));
  }
  add(document.createTextNode(text.slice(end)));
  return nodes;
}

function table(lines: string[], name: string): HTMLElement {
  // A | inside a cell has a \ before it, so never a space.
  const [head, , ...rows] = lines.map((line) => line.slice(2, -2).split(" | "));
  const row = (tag: "th" | "td", cells: string[]) =>
    element("tr", {}, ...cells.map((cell) => element(tag, {}, ...inline(cell, name))));
  return element(
    "table",
    {},
    element("thead", {}, row("th", head!)),
    element("tbody", {}, ...rows.map((cells) => row("td", cells))),
  );
}

/** One part of the report: they have an empty line between them. */
function block(text: string, name: string): HTMLElement {
  const lines = text.split("\n");
  if (text.startsWith("# ")) return element("h3", {}, ...inline(text.slice(2), name));
  if (text.startsWith("## ")) return element("h4", {}, ...inline(text.slice(3), name));
  if (text.startsWith("```")) return element("pre", {}, element("code", {}, lines.slice(1, -1).join("\n")));
  if (text.startsWith("| ")) return table(lines, name);
  if (text.startsWith("- ")) {
    return element("ul", {}, ...lines.map((line) => element("li", {}, ...inline(line.slice(2), name))));
  }
  return element("p", {}, ...inline(text, name));
}

async function goOn(name: string, button: HTMLButtonElement): Promise<void> {
  button.disabled = true; // until the state changes
  try {
    await ask(`/interviews/${encodeURIComponent(name)}/grading`, "POST");
    await refresh();
  } catch (error) {
    if (name === interviews.value) message.textContent = explain(error);
  }
  button.disabled = false;
}

function howFar(name: string, { folder, state, error }: View): HTMLElement[] {
  if (state in WORKING) return [element("p", {}, WORKING[state]!)];
  if (state === "not over") {
    return [
      element("p", {}, "This interview is not over. If the app stopped during it, confirm with this command that it is over. Then it can be graded here:"),
      element("pre", {}, element("code", {}, `interviewer end "${folder}"`)),
    ];
  }
  if (state === "rejected") {
    return [
      element("p", {}, "The scores are provisional, because grades were rejected. The report says which, under Checks."),
      element("p", { className: "problem" }, error ?? ""),
      element("p", {}, "To have the whole interview graded anew, move the files ", element("code", {}, "scoring_inputs.jsonl"), " and ", element("code", {}, "grading.json"), " out of this folder. Then a button for it appears here, which uses your Claude plan for all grades:"),
      element("pre", {}, element("code", {}, folder)),
    ];
  }
  if (!(state in OPEN)) return [];
  const [text, action] = OPEN[state]!;
  const button = element("button", { type: "button" }, action);
  button.addEventListener("click", () => void goOn(name, button));
  return [
    element("p", {}, text),
    ...(error ? [element("p", { className: "problem" }, error)] : []),
    element("p", {}, button, " If grades are missing, Claude gives them, which uses your Claude plan."),
  ];
}

function show(name: string, view: View): void {
  // Each part by itself: a report that is read stays as it is while the state changes.
  const now = [JSON.stringify([name, view.folder, view.state, view.error]), JSON.stringify([name, view.report])];
  if (now[0] !== shown[0]) progress.replaceChildren(...howFar(name, view));
  if (now[1] !== shown[1]) {
    const blocks = view.report?.trim().split("\n\n").map((text) => block(text, name));
    place.replaceChildren(...(blocks ?? []));
  }
  shown = now;
}

/** Never leave the scores of another interview under the name that is picked now. */
function clearOther(): void {
  if (owner === interviews.value) return;
  owner = interviews.value;
  shown = [];
  progress.replaceChildren();
  place.replaceChildren();
}

async function refresh(): Promise<void> {
  const mine = ++visit;
  clearOther();
  try {
    const names = await ask<string[]>("/interviews");
    if (mine !== visit) return;
    if (names.join("\n") !== Array.from(interviews.options, (option) => option.value).join("\n")) {
      const before = interviews.value;
      interviews.replaceChildren(...names.map((name) => element("option", {}, name)));
      if (names.includes(before)) interviews.value = before;
    }
    if (awaited && names.includes(awaited)) interviews.value = awaited;
    clearOther();
    find("#no-interviews").hidden = names.length > 0;
    find("#pick-interview").hidden = names.length === 0;
    const name = interviews.value;
    if (name) {
      const view = await ask<View>(`/interviews/${encodeURIComponent(name)}/report`);
      if (mine !== visit) return;
      show(name, view);
      if (name === awaited && !(view.state in WORKING)) {
        awaited = "";
        if (!chat.hidden) location.hash = "results-page"; // else the user does something else now
      }
    }
    message.textContent = "";
  } catch (error) {
    if (mine === visit) message.textContent = explain(error);
  }
}

/** Open the results of this interview once the app is done with it. "": of none, as a new one has begun. */
export function follow(name: string): void {
  awaited = name;
  if (name) void refresh();
}

interviews.addEventListener("change", () => {
  awaited = ""; // the user has picked another one
  void refresh();
});
addEventListener("hashchange", () => {
  if (location.hash === "#results-page") void refresh();
});
void refresh();
// The report can also be written again, such as after a new grading.
setInterval(() => {
  if (awaited || !page.hidden) void refresh();
}, REFRESH_MS);
