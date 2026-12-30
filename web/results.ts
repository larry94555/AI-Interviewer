// The results page. It shows report.md of an interview, which src/interviewer/report.py writes.
import { ask, explain } from "./api";
import { element, find } from "./dom";

type View = { folder: string; report: string | null }; // null: not written yet

const REFRESH_MS = 3000;

const page = find("[data-page=results-page]");
const chat = find("[data-page=chat-page]");
const interviews = find<HTMLSelectElement>("#interviews");
const place = find("#report");
const message = find("#results-message");

let awaited = ""; // the interview that has just ended, until its report is there
let owner = ""; // the interview that the report shown is of
let shown = ""; // what is shown, to change the page only for something new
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

function waiting(folder: string): HTMLElement[] {
  return [
    element("p", {}, "There is no report yet. Run these two commands, and it appears here:"),
    element("pre", {}, element("code", {}, `interviewer grade "${folder}"\ninterviewer gate "${folder}"`)),
    element("p", {}, "The first one uses your Claude plan. If the second one names a problem, it says what to do."),
  ];
}

function show(name: string, { folder, report }: View): void {
  const now = JSON.stringify([name, folder, report]);
  if (now === shown) return;
  shown = now;
  const blocks = report?.trim().split("\n\n").map((text) => block(text, name));
  place.replaceChildren(...(blocks ?? waiting(folder)));
}

/** Never leave the scores of another interview under the name that is picked now. */
function clearOther(): void {
  if (owner === interviews.value) return;
  owner = interviews.value;
  shown = "";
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
      if (name === awaited && view.report !== null) {
        awaited = "";
        if (!chat.hidden) location.hash = "results-page"; // else the user does something else now
      }
    }
    message.textContent = "";
  } catch (error) {
    if (mine === visit) message.textContent = explain(error);
  }
}

/** Open the report of this interview once it is there. "": of none, as a new one has begun. */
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
