// All text from the server is inserted with textContent, never as HTML.

const POLL_MS = 1000;
const TIMEOUT_MS = 2500;
const HISTORY_EVERY_MS = 15000;
const SAMPLES = 60;
const KEY_STORAGE = "watchdog-key";

const REASONS = {
  STARTUP: "השרת עלה לאחרונה ועוד אוסף מספיק דיווחים תקינים.",
  NO_SENSORS: "אין חיישנים רשומים, ולכן אין על מה להסתמך.",
  CRITICAL_SENSOR_UNHEALTHY: "חיישן קריטי לא תקין.",
  MAJORITY_UNHEALTHY: "יותר מדי חיישנים לא תקינים.",
  RECOVERING: "החיישנים חזרו. הרמזור החכם יחזור אחרי תקופת יציבות.",
  WATCHDOG_STALLED: "בדיקת הצומת נתקעה. צריך לבדוק את השרת.",
  HEALTHY: "אפשר לסמוך על החיישנים.",
};
const STATES = {
  UNKNOWN: "עוד לא שידר",
  ONLINE: "תקין",
  STALE: "שותק",
  FLAPPING: "מתנדנד",
  FAULTY: "מקולקל",
};
const FAULTS = {
  NO_IMAGE: "אין תמונה",
  LENS_BLOCKED: "העדשה חסומה",
  HARDWARE_FAILURE: "תקלת חומרה",
  OVERHEATING: "התחממות יתר",
  LOW_POWER: "מתח נמוך",
  INVALID_READING: "קריאה לא תקינה",
  UNKNOWN: "תקלה לא מזוהה",
};

const $ = (id) => document.getElementById(id);
const samples = new Map(); // sensor id -> recent states, oldest first
const lanes = new Map();
const alertCards = new Map();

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
}

// --- Sign ---

function rememberDecision(data) {
  const validMs = data.valid_for_seconds * 1000;
  // Two clocks: one may pause while the computer sleeps, the other may be set.
  decision = {
    data,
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

function showSign(look, title, reason) {
  $("sign").dataset.look = look;
  setText($("sign-title"), title);
  setText($("sign-reason"), reason);
}

function renderSign() {
  if (key === null) return;
  const isValid = isDecisionValid();
  $("sensors").classList.toggle("is-outdated", !isValid);
  $("sign-count").hidden = !isValid;
  if (!isValid) {
    document.title = "אין מידע עדכני";
    showSign(
      "unknown",
      "אין מידע עדכני",
      "אין תשובה מהשרת, ולכן מצב הצומת לא ידוע. המסך ימשיך לנסות להתחבר.",
    );
    return;
  }
  const { mode, reason, unhealthy_sensor_ids: unhealthy } = decision.data;
  const details = unhealthy.length ? ` לא תקינים: ${unhealthy.join(", ")}.` : "";
  const isSmart = mode === "SMART";
  document.title = isSmart ? "רמזור חכם פעיל" : "מצב חירום";
  showSign(
    isSmart ? "smart" : "fixed",
    isSmart ? "רמזור חכם פעיל" : "מצב חירום: רמזור לפי טיימר",
    (REASONS[reason] ?? reason) + details,
  );
}

// --- Sensors ---

function createLane(sensor) {
  const lane = element("li", "lane");
  const name = element("div", "lane-name");
  name.append(element("bdi", "", sensor.sensor_id), element("span", "", sensor.type));
  const road = element("div", "road");
  road.setAttribute("aria-hidden", "true");
  for (let i = 0; i < SAMPLES; i += 1) road.append(element("i"));
  const side = element("div");
  side.append(element("div", "lane-state"), createRemoveButton(sensor.sensor_id));
  lane.append(name, road, side);
  return lane;
}

function updateLane(lane, sensor) {
  lane.dataset.state = sensor.state;
  lane.classList.toggle("is-critical", sensor.is_critical);
  setText(lane.querySelector(".lane-state"), STATES[sensor.state] ?? sensor.state);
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

function recordSamples(sensors) {
  const ids = new Set(sensors.map((sensor) => sensor.sensor_id));
  for (const id of samples.keys()) if (!ids.has(id)) samples.delete(id);
  for (const { sensor_id: id, state } of sensors) {
    const recent = samples.get(id) ?? [];
    recent.push(state);
    samples.set(id, recent.slice(-SAMPLES));
  }
}

function renderSensors(sensors) {
  recordSamples(sensors);
  const criticalFirst = sensors.toSorted((a, b) => b.is_critical - a.is_critical);
  syncList($("lanes"), lanes, criticalFirst, (s) => s.sensor_id, createLane, updateLane);
  $("no-sensors").hidden = sensors.length > 0;
  const healthy = sensors.filter((sensor) => sensor.healthy).length;
  const count = `${healthy} מתוך ${sensors.length} חיישנים תקינים`;
  setText($("sign-count"), sensors.length ? count : "");
}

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
  syncList($("alerts"), alertCards, waiting, (a) => a.id, createAlert, () => {});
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
  const item = element("li", record.mode);
  const time = new Date(record.decided_at).toLocaleString("he-IL");
  item.append(
    element("strong", "", record.mode === "SMART" ? "רמזור חכם" : "מצב חירום"),
    element("span", "", REASONS[record.reason] ?? record.reason),
    element("span", "", time),
  );
  item.title = `${record.decided_at} (UTC)`;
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
  renderSensors([]);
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
    const [newDecision, sensors, alerts] = await Promise.all([
      call("GET", "/api/v1/junction/decision"),
      call("GET", "/api/v1/sensors/health"),
      call("GET", "/api/v1/alerts"),
    ]);
    if (current !== session) return;
    rememberDecision(newDecision);
    renderSensors(sensors);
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
