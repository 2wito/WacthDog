// The settings tab. Percentages on the page are ratios on the server.

import { act, call, explain, state } from "./api.js";
import { $, confirmTwice, setText } from "./dom.js";
import { SETTING_PROBLEMS, sensorsInRatio } from "./view.js";

const RATIOS = ["emergency_unhealthy_ratio", "recovery_healthy_ratio"];
const OPTIONAL = "emergency_unhealthy_count";
let saved = null;

export function startSettings() {
  const form = $("settings-form");
  form.addEventListener("input", renderSummary);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const changes = readChanges();
    if (Object.keys(changes).length === 0) {
      setText($("settings-error"), "");
      setText($("notice"), "אין שינויים לשמור.");
      return;
    }
    send($("settings-save"), "ההגדרות נשמרו ופועלות.", "PATCH", changes);
  });
  confirmTwice($("settings-reset"), "לאפס הכול? לחצו שוב", () =>
    send($("settings-reset"), "ההגדרות חזרו לברירת המחדל.", "DELETE"),
  );
}

export async function loadSettings() {
  try {
    show(await call("GET", "/settings"));
    setText($("settings-error"), "");
  } catch (error) {
    setText($("settings-error"), explain(error));
  }
}

function send(button, success, method, body) {
  const action = async () => show(await call(method, "/settings", body));
  return act(button, success, action, $("settings-error"), (error) => {
    const { problem, field } = error.body ?? {};
    if (field) $(field)?.focus();
    return SETTING_PROBLEMS[problem] ?? explain(error);
  });
}

function show({ values, limits }) {
  saved = values;
  for (const [name, value] of Object.entries(values)) {
    const input = $(name);
    const scale = RATIOS.includes(name) ? 100 : 1;
    [input.min, input.max] = limits[name].map((limit) => limit * scale);
    input.value = value === null ? "" : rounded(value * scale);
  }
  renderSummary();
}

function readChanges() {
  const changes = {};
  for (const [name, before] of Object.entries(saved ?? {})) {
    const value = readValue(name);
    if (value !== before) changes[name] = value;
  }
  return changes;
}

function readValue(name) {
  const text = $(name).value;
  if (name === OPTIONAL && text === "") return null;
  return RATIOS.includes(name) ? rounded(Number(text)) / 100 : Number(text);
}

const rounded = (number) => Math.round(number * 1000) / 1000;

export function renderSummary() {
  const total = state.sensors.length;
  const ratio = readValue("emergency_unhealthy_ratio");
  const recovery = readValue("recovery_healthy_ratio");
  setText($("emergency-now"), sensorsInRatio(ratio, total, "לא תקינים"));
  setText($("recovery-now"), sensorsInRatio(recovery, total, "תקינים"));
}
