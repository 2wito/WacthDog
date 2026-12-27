// The event log tab.

import { call, explain, nameOf, state } from "./api.js";
import { $, element, setOptions, setText } from "./dom.js";
import { EVENTS, describeEvent } from "./view.js";

const PAGE = 100;
const HOUR_MS = 3600 * 1000;

let nextBeforeId = null;
let isFirstPage = true;
let shown = ""; // Ids on screen, to leave an unchanged list alone.
let request = 0; // Only the answer to the newest request is shown.

export function startLog() {
  setOptions($("log-type"), Object.entries(EVENTS));
  for (const id of ["log-range", "log-type", "log-sensor", "log-since", "log-until"]) {
    $(id).addEventListener("change", () => refreshLog());
  }
  $("log-more").addEventListener("click", loadOlder);
  $("log-clear").addEventListener("click", () => showLogOf(""));
}

export function showLogOf(sensorId) {
  $("log-range").value = sensorId ? "ALL" : "24";
  $("log-type").value = "";
  if (sensorId) setOptions($("log-sensor"), [[sensorId, nameOf(sensorId)]]);
  $("log-sensor").value = sensorId;
  refreshLog();
}

/** Called regularly. Does not disturb someone who is reading older events. */
export async function pollLog() {
  if (isFirstPage) await refreshLog();
}

export function clearLog() {
  request += 1;
  shown = "";
  $("log-rows").replaceChildren();
}

async function refreshLog() {
  const current = ++request; // First, so a late answer cannot hide an error below.
  const isCustom = $("log-range").value === "CUSTOM";
  $("log-custom").hidden = !isCustom;
  const range = readRange();
  if (range === null) {
    setText($("log-error"), "שעת הסיום צריכה להיות אחרי שעת ההתחלה.");
    return;
  }
  try {
    const [page, ids] = await Promise.all([
      call("GET", `/events?${query(range)}`),
      call("GET", "/events/sensor-ids"),
    ]);
    if (current !== request) return;
    setText($("log-error"), "");
    const known = state.sensors.map((sensor) => sensor.sensor_id);
    const all = [...new Set([...known, ...ids])].map((id) => [id, nameOf(id)]);
    all.sort((a, b) => a[1].localeCompare(b[1], "en", { numeric: true }));
    setOptions($("log-sensor"), all);
    isFirstPage = true;
    showPage(page, true);
  } catch (error) {
    if (current === request) setText($("log-error"), explain(error));
  }
}

async function loadOlder() {
  const current = ++request;
  $("log-more").disabled = true;
  try {
    const older = `${query(readRange())}&before_id=${nextBeforeId}`;
    const page = await call("GET", `/events?${older}`);
    if (current !== request) return;
    isFirstPage = false;
    showPage(page, false);
  } catch (error) {
    if (current === request) setText($("log-error"), explain(error));
  } finally {
    $("log-more").disabled = false;
  }
}

/** Null if the custom range is the wrong way round. */
function readRange() {
  const choice = $("log-range").value;
  if (choice === "ALL") return {};
  if (choice !== "CUSTOM") {
    return { since: new Date(Date.now() - Number(choice) * HOUR_MS) };
  }
  const since = $("log-since").value && new Date($("log-since").value);
  const until = $("log-until").value && new Date($("log-until").value);
  if (since && until && since > until) return null;
  // The chosen minute is included.
  return { since, until: until && new Date(until.getTime() + 60_000) };
}

function query(range) {
  const parameters = new URLSearchParams({ limit: PAGE });
  if (range.since) parameters.set("since", range.since.toISOString());
  if (range.until) parameters.set("until", range.until.toISOString());
  if ($("log-type").value) parameters.set("type", $("log-type").value);
  if ($("log-sensor").value) parameters.set("sensor_id", $("log-sensor").value);
  return parameters;
}

function showPage({ events, next_before_id: next }, isNew) {
  nextBeforeId = next;
  $("log-more").hidden = next === null;
  const names = events.map((event) => event.sensor_id && nameOf(event.sensor_id));
  const signature = JSON.stringify([events.map((event) => event.id), names]);
  if (isNew && signature === shown) return;
  if (isNew) $("log-rows").replaceChildren();
  shown = isNew ? signature : "";
  $("log-rows").append(...events.map(createRow));
  const isEmpty = $("log-rows").children.length === 0;
  $("log-empty").hidden = !isEmpty;
  $("log-table").hidden = isEmpty;
}

function createRow(event) {
  const { level, text } = describeEvent(event, nameOf);
  const row = element("tr", level);
  const time = element("td", "log-time");
  time.textContent = new Date(event.occurred_at).toLocaleString("he-IL");
  time.title = `${event.occurred_at} (UTC)`;
  const sensor = element("td", "log-sensor");
  if (event.sensor_id) sensor.append(element("bdi", "", nameOf(event.sensor_id)));
  const type = element("td", "log-type", EVENTS[event.type] ?? event.type);
  const details = element("td", "log-text", text);
  details.dir = "auto";
  row.append(time, type, sensor, details);
  return row;
}
