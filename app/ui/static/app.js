// All text from the server is inserted with textContent, never as HTML.

import {
  FAULTS,
  REASONS,
  STATES,
  decisionLevel,
  describeHeartbeat,
  describeJunction,
  describeLight,
  filterSensors,
  matchesState,
  sensorLevel,
  sortSensors,
} from "./view.js";

const POLL_MS = 1000;
const TIMEOUT_MS = 2500;
const HISTORY_EVERY_MS = 15000;
const SAMPLES = 60;
const KEY_STORAGE = "watchdog-key";
const STATE_FILTERS = { ALL: "הכול", UNHEALTHY: "לא תקינים", ...STATES };

const $ = (id) => document.getElementById(id);
const samples = new Map(); // sensor id -> recent states, oldest first
const lanes = new Map();
const alertCards = new Map();
const stateButtons = new Map();

let sensors = []; // The latest answer, before filtering.
let stateFilter = "ALL";

let key = sessionStorage.getItem(KEY_STORAGE);
let session = 0; // Changes on login and logout, so late answers are ignored.
let decision = null;
let historyMode = null;
let historyAt = -Infinity;

class ApiError extends Error {
  constructor(status) {
    super(`HTTP ${status}`);
    this.status = status;
  }
}

async function call(method, path, body) {
  const response = await fetch(path, {
    method,
    headers: { "X-API-Key": key ?? "", "Content-Type": "application/json" },
    body: body && JSON.stringify(body),
    signal: AbortSignal.timeout(TIMEOUT_MS),
    cache: "no-store",
  });
  if (!response.ok) throw new ApiError(response.status);
  return response.status === 204 ? null : response.json();
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function setText(node, text) {
  // Unchanged text is left alone, so screen readers do not repeat it.
  if (node.textContent !== text) node.textContent = text;
}

/** Update a list in place, so focus and half-finished clicks survive. */
function syncList(container, nodes, items, idOf, create, update) {
  const focused = document.activeElement;
  const wanted = new Set(items.map(idOf));
  for (const [id, node] of nodes) {
    if (!wanted.has(id)) {
      node.remove();
      nodes.delete(id);
    }
  }
  items.forEach((item, index) => {
    const id = idOf(item);
    if (!nodes.has(id)) nodes.set(id, create(item));
    const node = nodes.get(id);
    if (container.children[index] !== node) {
      container.insertBefore(node, container.children[index] ?? null);
    }
    update(node, item);
  });
  // Moving a node drops its focus.
  if (container.contains(focused)) focused.focus({ preventScroll: true });
}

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
  if (key === null) return;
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
  const { level, title, text } = describeJunction(decision.data);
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
  const name = element("div");
  name.append(
    element("bdi", "", sensor.sensor_id),
    element("span", "lane-type", sensor.type),
  );
  const status = element("div");
  status.append(element("div", "lane-state"), element("div", "lane-seen"));
  const road = element("div", "road");
  road.setAttribute("aria-hidden", "true");
  for (let i = 0; i < SAMPLES; i += 1) road.append(element("i"));
  lane.append(name, status, road, createRemoveButton(sensor.sensor_id));
  return lane;
}

function updateLane(lane, sensor) {
  lane.className = `lane ${sensorLevel(sensor)}`;
  lane.classList.toggle("is-critical", sensor.is_critical);
  setText(lane.querySelector(".lane-type"), sensor.type);
  setText(lane.querySelector(".lane-state"), STATES[sensor.state] ?? sensor.state);
  const seen = describeHeartbeat(sensor.seconds_since_heartbeat);
  setText(lane.querySelector(".lane-seen"), seen);
  const recent = samples.get(sensor.sensor_id) ?? [];
  const offset = SAMPLES - recent.length;
  lane.querySelectorAll(".road i").forEach((cell, index) => {
    cell.className = recent[index - offset] ?? "";
  });
}

function createRemoveButton(sensorId) {
  const button = element("button", "quiet", "הסרה");
  button.type = "button";
  button.setAttribute("aria-label", `הסרת ${sensorId}`);
  const reset = () => {
    button.classList.remove("confirming");
    button.textContent = "הסרה";
    button.setAttribute("aria-label", `הסרת ${sensorId}`);
  };
  button.addEventListener("click", () => {
    if (!button.classList.contains("confirming")) {
      button.classList.add("confirming");
      button.textContent = "להסיר?";
      button.setAttribute("aria-label", `לחיצה נוספת תסיר את ${sensorId}`);
      setTimeout(reset, 4000);
      return;
    }
    act(button, `${sensorId} הוסר.`, () =>
      call("DELETE", `/api/v1/sensors/${encodeURIComponent(sensorId)}`),
    ).then(reset);
  });
  return button;
}

function recordSamples() {
  const ids = new Set(sensors.map((sensor) => sensor.sensor_id));
  for (const id of samples.keys()) if (!ids.has(id)) samples.delete(id);
  for (const { sensor_id: id, state } of sensors) {
    const recent = samples.get(id) ?? [];
    recent.push(state);
    samples.set(id, recent.slice(-SAMPLES));
  }
}

function receiveSensors(latest) {
  sensors = latest;
  recordSamples();
  renderTypes();
  renderSensors();
}

/** Also called when a filter changes, without waiting for the server. */
function renderSensors() {
  const filter = {
    state: stateFilter,
    type: $("filter-type").value,
    name: $("filter-name").value,
  };
  const shown = filterSensors(sensors, filter);
  const sorted = sortSensors(shown, $("sort").value);
  syncList($("lanes"), lanes, sorted, (s) => s.sensor_id, createLane, updateLane);
  renderStateButtons();

  const isFiltered = filter.state !== "ALL" || filter.type || filter.name.trim();
  $("clear").hidden = !isFiltered;
  $("no-sensors").hidden = shown.length > 0;
  setText(
    $("no-sensors"),
    sensors.length
      ? "אין חיישנים שמתאימים לסינון."
      : "אין חיישנים רשומים. רשמו את החיישן הראשון כדי להתחיל לנטר את הצומת.",
  );
  const isProblem = (sensor) => !sensor.healthy;
  const hidden = sensors.filter(isProblem).length - shown.filter(isProblem).length;
  $("hidden-problems").hidden = hidden === 0;
  setText($("hidden-problems"), `הסינון מסתיר חיישנים לא תקינים: ${hidden}.`);
}

function renderStateButtons() {
  const update = (button, [state]) => {
    const count = sensors.filter((sensor) => matchesState(sensor, state)).length;
    setText(button.querySelector("strong"), String(count));
    button.setAttribute("aria-pressed", String(state === stateFilter));
    const isProblem = state !== "ALL" && state !== "ONLINE";
    button.classList.toggle("has-problems", isProblem && count > 0);
  };
  const create = ([state, label]) => {
    const button = element("button", "", label);
    button.type = "button";
    button.append(element("strong"));
    button.addEventListener("click", () => {
      stateFilter = state;
      renderSensors();
    });
    return button;
  };
  const states = Object.entries(STATE_FILTERS);
  syncList($("states"), stateButtons, states, ([state]) => state, create, update);
}

/** The chosen type stays listed even if its last sensor was removed. */
function renderTypes() {
  const select = $("filter-type");
  const types = new Set(sensors.map((sensor) => sensor.type));
  const known = [...types].sort((a, b) => a.localeCompare(b, "he"));
  if (select.value) types.add(select.value);
  const wanted = [...types].sort((a, b) => a.localeCompare(b, "he"));
  const listed = [...select.options].slice(1).map((option) => option.value);
  if (JSON.stringify(wanted) === JSON.stringify(listed)) return;
  const chosen = select.value;
  select.replaceChildren(select.options[0], ...wanted.map((type) => new Option(type, type)));
  select.value = chosen;
  $("known-types").replaceChildren(...known.map((type) => new Option(type, type)));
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
  title.append(" ב-", element("bdi", "", alert.sensor_id));
  text.append(title);
  if (alert.fault_message) {
    const message = element("p", "", alert.fault_message);
    message.dir = "auto"; // Often English inside a Hebrew page.
    text.append(message);
  }
  const button = element("button", "", "אישור (Acknowledge)");
  button.type = "button";
  button.addEventListener("click", () =>
    act(button, `ההתראה על ${alert.sensor_id} הושתקה. החיישן עדיין לא תקין.`, () =>
      call("POST", `/api/v1/alerts/${encodeURIComponent(alert.id)}/acknowledge`),
    ),
  );
  card.append(text, button);
  return card;
}

function renderAlerts(alerts) {
  const waiting = alerts.filter((alert) => alert.needs_attention);
  const critical = new Set(sensors.filter((s) => s.is_critical).map((s) => s.sensor_id));
  const update = (card, alert) =>
    card.classList.toggle("emergency", critical.has(alert.sensor_id));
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
  const records = await call("GET", "/api/v1/junction/decisions?limit=8");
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

// --- Actions ---

function explain(error) {
  if (!(error instanceof ApiError)) return "השרת לא ענה. נסו שוב.";
  const texts = {
    401: "המפתח הזה לא מורשה לפעולה. צריך להיכנס עם מפתח הניהול.",
    404: "הפריט כבר לא קיים.",
    409: "כבר רשום חיישן עם המזהה הזה.",
    422: "הפרטים לא תקינים. במזהה מותרות אותיות באנגלית, ספרות, נקודה, מקף וקו תחתון.",
    503: "השמירה בשרת לא זמינה, ולכן דבר לא השתנה. נסו שוב.",
  };
  return texts[error.status] ?? `השרת החזיר שגיאה ${error.status}.`;
}

/** Run one user action and say what happened. Returns whether it worked. */
async function act(button, success, action, errorNode = $("notice")) {
  button.disabled = true;
  setText($("notice"), "");
  try {
    await action();
    setText($("notice"), success);
    return true;
  } catch (error) {
    setText(errorNode, explain(error));
    return false;
  } finally {
    button.disabled = false;
  }
}

$("add").addEventListener("submit", async (event) => {
  event.preventDefault();
  setText($("add-error"), "");
  const sensor = {
    id: $("add-id").value.trim(),
    type: $("add-type").value.trim(),
    is_critical: $("add-critical").checked,
  };
  const form = event.currentTarget;
  const worked = await act(
    event.submitter ?? form.querySelector("button"),
    `${sensor.id} נרשם וממתין לדופק ראשון.`,
    () => call("POST", "/api/v1/sensors", sensor),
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
  key = null;
  $("open-access").hidden = true;
  $("logout").hidden = false;
  session += 1;
  decision = null;
  historyAt = -Infinity;
  sessionStorage.removeItem(KEY_STORAGE);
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
  key = typed;
  session += 1;
  $("key").value = "";
  setText($("login-error"), "");
  sessionStorage.setItem(KEY_STORAGE, key);
  showDashboard(true);
  refresh();
});
$("logout").addEventListener("click", () => logOut());

async function refresh() {
  const current = session;
  try {
    const [newDecision, newSensors, alerts] = await Promise.all([
      call("GET", "/api/v1/junction/decision"),
      call("GET", "/api/v1/sensors/health"),
      call("GET", "/api/v1/alerts"),
    ]);
    if (current !== session) return;
    rememberDecision(newDecision);
    receiveSensors(newSensors);
    renderAlerts(alerts);
    renderSign();
    const system = await fetch("/health", { signal: AbortSignal.timeout(TIMEOUT_MS) });
    $("storage-warning").hidden = (await system.json()).status !== "degraded";
    await refreshHistory(current);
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
    await call("GET", "/api/v1/junction/decision");
  } catch {
    return; // A key is needed, or there is no answer: show the login.
  }
  if (current !== session) return;
  key = "";
  $("open-access").hidden = false;
  $("logout").hidden = true;
  showDashboard(true);
}

async function poll() {
  if (key !== null) await refresh();
  setTimeout(poll, POLL_MS);
}

setInterval(renderSign, 500);
showDashboard(false);
await enterIfOpen();
if (key !== null) showDashboard(true);
poll();
