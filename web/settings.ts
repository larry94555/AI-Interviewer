// The settings page. src/interviewer/settings_edit.py is the other side, and checks every change.
import { ask, explain } from "./api";
import { element, find } from "./dom";

type Setting = {
  name: string;
  meaning: string;
  value: number | string;
  default: number | string;
  source: string;
  fixed: boolean; // by an environment variable
  choices: string[];
  limits: [number, number] | null;
};
type View = { file: string; settings: Setting[]; waiting: string[] };
type Field = HTMLInputElement | HTMLSelectElement;

const form = find<HTMLFormElement>("#settings");
const fields = find<HTMLFieldSetElement>("#settings-fields");
const waiting = find("#waiting");
const message = find("#settings-message");
const state = find("#settings-state");
const save = find<HTMLButtonElement>("#settings-save");
const discard = find<HTMLButtonElement>("#settings-discard");

let shown: { setting: Setting; field: Field; before: string }[] = [];
let visit = 0; // goes up when the settings are asked for, so that only the last answer is shown

/** What was changed here and is not saved, by the name of the setting. Folders exactly as typed. */
const changes = () =>
  Object.fromEntries(
    shown
      .filter(({ setting, field, before }) => !setting.fixed && field.value !== before)
      .map(({ setting, field }) => [setting.name, setting.limits ? Number(field.value) : field.value]),
  );
const changed = () => Object.keys(changes()).length > 0;

function touch(): void {
  save.disabled = !changed();
  discard.textContent = changed() ? "Discard changes" : "Load again";
  state.textContent = changed() ? "Not saved yet." : "";
}

function makeField({ name, value, fixed, choices, limits }: Setting): Field {
  const same = { id: `setting-${name}`, disabled: fixed, oninput: touch };
  if (choices.length) {
    const select = element("select", same, ...choices.map((choice) => element("option", {}, choice)));
    select.value = String(value);
    return select;
  }
  const field = element("input", { ...same, type: limits ? "number" : "text", required: true });
  if (limits) [field.min, field.max] = limits.map(String) as [string, string];
  field.value = String(value);
  return field;
}

function origin({ source, fixed, default: usual, limits }: Setting): string {
  const from = fixed
    ? `Set by the environment variable ${source}, which wins over the file: change it there.`
    : source === "default"
      ? "Not changed."
      : "Set in the file.";
  return `${from} Default: ${usual}.${limits ? ` From ${limits[0]} to ${limits[1]}.` : ""}`;
}

function show(view: View): void {
  shown = view.settings.map((setting) => {
    const field = makeField(setting);
    return { setting, field, before: field.value };
  });
  fields.replaceChildren(
    ...shown.map(({ setting, field }) =>
      element(
        "div",
        { className: "setting" },
        element("label", { htmlFor: field.id }, setting.name),
        element("p", {}, setting.meaning),
        field,
        element("p", { className: "origin" }, origin(setting)),
      ),
    ),
  );
  find("#settings-file").textContent = view.file;
  waiting.hidden = view.waiting.length === 0;
  waiting.textContent =
    `The running app still uses the old value of ${view.waiting.join(", ")}. ` +
    "To use the new one, press Ctrl+C in the console and start interviewer serve again. " +
    "Other commands use it at once, when run in the same folder.";
  touch();
}

/** Show what the app answers, with everything locked until then. */
async function request(work: () => Promise<View>, done: string): Promise<void> {
  const mine = ++visit;
  fields.disabled = save.disabled = discard.disabled = true;
  message.textContent = "";
  try {
    const view = await work();
    if (mine !== visit) return;
    show(view);
    state.textContent = done;
  } catch (error) {
    if (mine !== visit) return;
    touch();
    message.textContent = explain(error);
  }
  fields.disabled = discard.disabled = false;
}

/** Called each time the app is connected. What was typed and is not saved stays. */
export async function load(): Promise<void> {
  if (!changed()) await request(() => ask<View>("/settings"), "");
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  void request(() => ask<View>("/settings", "PATCH", { changes: changes() }), "Saved.");
});
discard.addEventListener("click", () => void request(() => ask<View>("/settings"), ""));
addEventListener("beforeunload", (event) => {
  if (changed()) event.preventDefault();
});
