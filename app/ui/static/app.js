// The monitoring tab, signing in, and the regular refresh of everything.

import { ApiError, TIMEOUT_MS, act, call, nameOf, saveKey, state } from "./api.js";
import { $, element, setOptions, setText, syncList } from "./dom.js";
import { openEditor, startEditor } from "./editor.js";
import { sensorIcon } from "./icons.js";
import { clearLog, pollLog, showLogOf, startLog } from "./log.js";
import { loadSettings, renderSummary, startSettings } from "./settings.js";
import {
  FAULTS,
  REASONS,
  STATES,
  decisionLevel,
  describeHeartbeat,
  describeJunction,
  describeLight,
  filterSensors,
  iconKind,
  matchesState,
  sensorLevel,
  sortSensors,
} from "./view.js";

const POLL_MS = 1000;
const HISTORY_EVERY_MS = 15000;
const LOG_EVERY_MS = 5000;
const SAMPLES = 60;
const STATE_FILTERS = { ALL: "הכול", UNHEALTHY: "לא תקינים", ...STATES };

const samples = new Map(); // sensor id -> recent states, oldest first
const lanes = new Map();
const alertCards = new Map();
const stateButtons = new Map();

let stateFilter = "ALL";

let session = 0; // Changes on login and logout, so late answers are ignored.
let decision = null;
let historyMode = null;
let historyAt = -Infinity;
let logAt = -Infinity;

// --- Sign ---

function rememberDecision(data) {
  const validMs = data.valid_for_seconds * 1000;
  // Two clocks: one may pause while the computer sleeps, the other may be set.
  decision = {
    data,
    receivedAt: performance.now(),
    monotonicEnd: performance.now() + validMs,
    wallEnd: Date.now() + validMs,
  };
}

function isDecisionValid() {
  return (
    decision !== null &&
    performance.now() < decision.monotonicEnd &&
    Date.now() < decision.wallEnd
  );
}

function showSign(level, title, reason, light = "") {
  $("sign").dataset.level = level;
  setText($("sign-title"), title);
  setText($("sign-reason"), reason);
  setText($("sign-light"), light);
}

function renderSign() {
  if (state.key === null) return;
  const isValid = isDecisionValid();
  $("sensors").classList.toggle("is-outdated", !isValid);
  if (!isValid) {
    document.title = "אין מידע עדכני";
    showSign(
      "unknown",
      "אין מידע עדכני",
      "אין תשובה מהשרת, ולכן מצב הצומת לא ידוע. המסך ימשיך לנסות להתחבר.",
    );
    return;
  }
  const { level, title, text } = describeJunction(decision.data, nameOf);
  document.title = title;
  showSign(level, title, text, describeLight(decision.data.mode, smartInSeconds()));
}

function smartInSeconds() {
  const atReceipt = decision.data.smart_in_seconds;
  if (atReceipt === null) return null;
  return Math.max(0, atReceipt - (performance.now() - decision.receivedAt) / 1000);
}

// --- Sensors ---

function createLane(sensor) {
  const lane = element("li", "lane");
  const name = element("div", "lane-name");
  const text = element("div");
  text.append(element("bdi"), element("span", "lane-type"));
  name.append(element("span", "lane-icon"), text);
  const status = element("div");
  status.append(element("div", "lane-state"), element("div", "lane-seen"));
  const road = element("div", "road");
  road.setAttribute("aria-hidden", "true");
  for (let i = 0; i < SAMPLES; i += 1) road.append(element("i"));
  const edit = element("button", "quiet", "עריכה");
  edit.type = "button";
  edit.addEventListener("click", () => openEditor(sensor.sensor_id));
  lane.append(name, status, road, edit);
  return lane;
}

function updateLane(lane, sensor) {
  const { sensor_id: id, name, type } = sensor;
  lane.className = `lane ${sensorLevel(sensor)}`;
  lane.classList.toggle("is-critical", sensor.is_critical);
  setText(lane.querySelector("bdi"), name);
  lane.querySelector("bdi").title = `מזהה: ${id}`;
  setText(lane.querySelector(".lane-type"), type);
  const kind = iconKind(type, id);
  if (lane.dataset.kind !== kind) {
    lane.dataset.kind = kind;
    lane.querySelector(".lane-icon").replaceChildren(sensorIcon(kind));
  }
  lane.querySelector("button").setAttribute("aria-label", `עריכת ${name}`);
  setText(lane.querySelector(".lane-state"), STATES[sensor.state] ?? sensor.state);
  const seen = describeHeartbeat(sensor.seconds_since_heartbeat);
  setText(lane.querySelector(".lane-seen"), seen);
  const recent = samples.get(id) ?? [];
  const offset = SAMPLES - recent.length;
  lane.querySelectorAll(".road i").forEach((cell, index) => {
    cell.className = recent[index - offset] ?? "";
  });
}

function recordSamples() {
  const ids = new Set(state.sensors.map((sensor) => sensor.sensor_id));
  for (const id of samples.keys()) if (!ids.has(id)) samples.delete(id);
  for (const { sensor_id: id, state: health } of state.sensors) {
    const recent = samples.get(id) ?? [];
    recent.push(health);
    samples.set(id, recent.slice(-SAMPLES));
  }
}

function receiveSensors(latest) {
  state.sensors = latest;
  recordSamples();
  const types = [...new Set(latest.map((sensor) => sensor.type))];
  types.sort((a, b) => a.localeCompare(b, "he"));
  setOptions($("filter-type"), types.map((type) => [type, type]));
  if ($("known-types").dataset.types !== types.join("\n")) {
    $("known-types").dataset.types = types.join("\n");
    $("known-types").replaceChildren(...types.map((type) => new Option(type, type)));
  }
  renderSensors();
  renderSummary();
}

/** Also called when a filter changes, without waiting for the server. */
function renderSensors() {
  const filter = {
    state: stateFilter,
    type: $("filter-type").value,
    name: $("filter-name").value,
  };
  const shown = filterSensors(state.sensors, filter);
  const sorted = sortSensors(shown, $("sort").value);
  syncList($("lanes"), lanes, sorted, (s) => s.sensor_id, createLane, updateLane);
  renderStateButtons();

  const isFiltered = filter.state !== "ALL" || filter.type || filter.name.trim();
  $("clear").hidden = !isFiltered;
  $("no-sensors").hidden = shown.length > 0;
  setText(
    $("no-sensors"),
    state.sensors.length
      ? "אין חיישנים שמתאימים לסינון."
      : "אין חיישנים רשומים. רשמו את החיישן הראשון כדי להתחיל לנטר את הצומת.",
  );
  const isProblem = (sensor) => !sensor.healthy;
  const hidden = state.sensors.filter(isProblem).length - shown.filter(isProblem).length;
  $("hidden-problems").hidden = hidden === 0;
  setText($("hidden-problems"), `הסינון מסתיר חיישנים לא תקינים: ${hidden}.`);
}

function renderStateButtons() {
  const update = (button, [value]) => {
    const count = state.sensors.filter((sensor) => matchesState(sensor, value)).length;
    setText(button.querySelector("strong"), String(count));
    button.setAttribute("aria-pressed", String(value === stateFilter));
    const isProblem = value !== "ALL" && value !== "ONLINE";
    button.classList.toggle("has-problems", isProblem && count > 0);
  };
  const create = ([value, label]) => {
    const button = element("button", "", label);
    button.type = "button";
    button.append(element("strong"));
    button.addEventListener("click", () => {
      stateFilter = value;
      renderSensors();
    });
    return button;
  };
  const states = Object.entries(STATE_FILTERS);
  syncList($("states"), stateButtons, states, ([value]) => value, create, update);
}

function clearFilters() {
  stateFilter = "ALL";
  $("filter-type").value = "";
  $("filter-name").value = "";
  renderSensors();
}

$("filter-name").addEventListener("input", renderSensors);
$("filter-type").addEventListener("change", renderSensors);
$("sort").addEventListener("change", renderSensors);
$("clear").addEventListener("click", clearFilters);

// --- Alerts ---

function createAlert(alert) {
  const card = element("div", "alert");
  const text = element("div");
  const title = element("strong", "", FAULTS[alert.fault_code] ?? alert.fault_code);
  title.append(" ב-", element("bdi"));
  text.append(title);
  if (alert.fault_message) {
    const message = element("p", "", alert.fault_message);
    message.dir = "auto"; // Often English inside a Hebrew page.
    text.append(message);
  }
  const button = element("button", "", "אישור (Acknowledge)");
  button.type = "button";
  button.addEventListener("click", () =>
    act(button, `ההתראה על ${nameOf(alert.sensor_id)} הושתקה. החיישן עדיין לא תקין.`, () =>
      call("POST", `/alerts/${encodeURIComponent(alert.id)}/acknowledge`),
    ),
  );
  card.append(text, button);
  return card;
}

function renderAlerts(alerts) {
  const waiting = alerts.filter((alert) => alert.needs_attention);
  const critical = new Set(state.sensors.filter((s) => s.is_critical).map((s) => s.sensor_id));
  const update = (card, alert) => {
    setText(card.querySelector("bdi"), nameOf(alert.sensor_id));
    card.classList.toggle("emergency", critical.has(alert.sensor_id));
  };
  const criticalFirst = waiting.toSorted(
    (a, b) => critical.has(b.sensor_id) - critical.has(a.sensor_id),
  );
  syncList($("alerts"), alertCards, criticalFirst, (a) => a.id, createAlert, update);
  $("no-alerts").hidden = waiting.length > 0;
}

// --- History ---

async function refreshHistory(current) {
  const mode = decision?.data.mode;
  if (mode === historyMode && performance.now() - historyAt < HISTORY_EVERY_MS) return;
  const records = await call("GET", "/junction/decisions?limit=8");
  if (current !== session) return;
  historyMode = mode;
  historyAt = performance.now();
  $("history").replaceChildren(...records.map(createHistoryItem));
}

function createHistoryItem(record) {
  const { mode, reason, decided_at: decidedAt } = record;
  // A later failure of a regular sensor is not part of this change.
  const item = element("li", decisionLevel(mode, reason, 0));
  const time = new Date(decidedAt).toLocaleString("he-IL");
  item.append(
    element("strong", "", mode === "SMART" ? "חזרה לפעולה לפי החיישנים" : "מעבר לטיימר"),
    element("span", "", REASONS[reason] ?? reason),
    element("span", "", time),
  );
  item.title = `${decidedAt} (UTC)`;
  return item;
}

// --- Registration ---

$("add").addEventListener("submit", async (event) => {
  event.preventDefault();
  const sensor = {
    id: $("add-id").value.trim(),
    name: $("add-name").value.trim(),
    type: $("add-type").value.trim(),
    is_critical: $("add-critical").checked,
  };
  const form = event.currentTarget;
  const worked = await act(
    event.submitter ?? form.querySelector("button"),
    `${sensor.name || sensor.id} נרשם וממתין לדופק ראשון.`,
    () => call("POST", "/sensors", sensor),
    $("add-error"),
  );
  if (worked) form.reset();
});

// --- Session and polling ---

function showDashboard(isOpen) {
  $("login").hidden = isOpen;
  $("dashboard").hidden = !isOpen;
}

function logOut(message = "") {
  saveKey(null);
  $("open-access").hidden = true;
  $("logout").hidden = false;
  session += 1;
  decision = null;
  historyAt = -Infinity;
  clearLog();
  $("editor").close();
  samples.clear();
  clearFilters();
  receiveSensors([]);
  renderAlerts([]);
  $("history").replaceChildren();
  setText($("notice"), "");
  setText($("login-error"), message);
  document.title = "ניטור צומת";
  showSign("unknown", "ניטור צומת", "כדי לראות את מצב הצומת, הזינו מפתח גישה.");
  showDashboard(false);
}

$("login").addEventListener("submit", (event) => {
  event.preventDefault();
  const typed = $("key").value.trim();
  if (!/^[!-~]+$/.test(typed)) {
    setText($("login-error"), "במפתח יש רק אותיות באנגלית, ספרות וסימנים.");
    return;
  }
  saveKey(typed);
  session += 1;
  $("key").value = "";
  setText($("login-error"), "");
  showDashboard(true);
  showTab();
  refresh();
});
$("logout").addEventListener("click", () => logOut());

async function refresh() {
  const current = session;
  try {
    const [newDecision, newSensors, alerts] = await Promise.all([
      call("GET", "/junction/decision"),
      call("GET", "/sensors/health"),
      call("GET", "/alerts"),
    ]);
    if (current !== session) return;
    rememberDecision(newDecision);
    receiveSensors(newSensors);
    renderAlerts(alerts);
    renderSign();
    const system = await fetch("/health", { signal: AbortSignal.timeout(TIMEOUT_MS) });
    $("storage-warning").hidden = (await system.json()).status !== "degraded";
    await refreshHistory(current);
    if (currentTab() === "log" && performance.now() - logAt >= LOG_EVERY_MS) {
      logAt = performance.now();
      await pollLog();
    }
  } catch (error) {
    if (current === session && error instanceof ApiError && error.status === 401) {
      logOut("המפתח לא תקין. בדקו שהעתקתם אותו במלואו.");
    }
    // Any other failure lets the decision expire, and the sign says so.
  }
}

/** Skip the login when the server is set to allow everyone. */
async function enterIfOpen() {
  const current = session;
  try {
    await call("GET", "/junction/decision");
  } catch {
    return; // A key is needed, or there is no answer: show the login.
  }
  if (current !== session) return;
  saveKey("");
  $("open-access").hidden = false;
  $("logout").hidden = true;
  showDashboard(true);
}

async function poll() {
  if (state.key !== null) await refresh();
  setTimeout(poll, POLL_MS);
}

// --- Tabs ---

const TABS = ["monitor", "log", "settings"];

function currentTab() {
  const name = location.hash.slice(1);
  return TABS.includes(name) ? name : "monitor";
}

function showTab() {
  const current = currentTab();
  for (const name of TABS) {
    $(`view-${name}`).hidden = name !== current;
    const link = $(`tab-${name}`);
    if (name === current) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  setText($("notice"), "");
  if (state.key === null) return;
  if (current === "settings") loadSettings();
  if (current === "log") pollLog();
}

function showSensorLog(sensorId) {
  location.hash = "log";
  showLogOf(sensorId);
}

window.addEventListener("hashchange", showTab);
startEditor(showSensorLog, () => refresh());
startLog();
startSettings();

setInterval(renderSign, 500);
showDashboard(false);
await enterIfOpen();
if (state.key !== null) showDashboard(true);
showTab();
poll();
