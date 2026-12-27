// What the page says and in which order. No DOM here, so it is easy to test.

export const REASONS = {
  STARTUP: "השרת עלה לאחרונה ובודק שהחיישנים יציבים.",
  NO_SENSORS: "אין חיישנים רשומים, ולכן אין על מה להסתמך.",
  CRITICAL_SENSOR_UNHEALTHY: "חיישן קריטי לא תקין.",
  MAJORITY_UNHEALTHY: "יותר מדי חיישנים לא תקינים.",
  RECOVERING: "התקלה עברה, ובודקים שהחיישנים יציבים.",
  WATCHDOG_STALLED: "בדיקת הצומת נתקעה. צריך לבדוק את השרת.",
  HEALTHY: "אפשר לסמוך על החיישנים.",
};
export const STATES = {
  FAULTY: "מקולקל",
  STALE: "שותק",
  FLAPPING: "מתנדנד",
  UNKNOWN: "עוד לא שידר",
  ONLINE: "תקין",
};
export const FAULTS = {
  NO_IMAGE: "אין תמונה",
  LENS_BLOCKED: "העדשה חסומה",
  HARDWARE_FAILURE: "תקלת חומרה",
  OVERHEATING: "התחממות יתר",
  LOW_POWER: "מתח נמוך",
  INVALID_READING: "קריאה לא תקינה",
  UNKNOWN: "תקלה לא מזוהה",
};

// The junction runs on the timer, but nothing is wrong right now.
const CALM_REASONS = new Set(["STARTUP", "RECOVERING", "NO_SENSORS"]);
const MOST_URGENT_FIRST = Object.keys(STATES);
const MAX_NAMES = 4;

/** `ok`, `warning` or `emergency`. Anything unrecognised is an emergency. */
export function decisionLevel(mode, reason, unhealthyCount) {
  if (mode === "SMART") return unhealthyCount ? "warning" : "ok";
  return CALM_REASONS.has(reason) ? "warning" : "emergency";
}

export function sensorLevel(sensor) {
  if (sensor.healthy) return "ok";
  return sensor.is_critical ? "emergency" : "warning";
}

export function describeJunction(decision, nameOf = (id) => id) {
  const { mode, reason } = decision;
  const unhealthy = decision.unhealthy_sensor_ids.map(nameOf);
  const level = decisionLevel(mode, reason, unhealthy.length);
  const broken = unhealthy.length ? ` לא תקינים: ${listNames(unhealthy)}.` : "";
  const reasonText = REASONS[reason] ?? reason;
  const titles = { STARTUP: "המערכת עולה", NO_SENSORS: "אין חיישנים" };
  if (level === "ok") {
    return { level, title: "מצב תקין", text: "כל החיישנים תקינים." };
  }
  if (level === "emergency") {
    return { level, title: "מצב חירום", text: reasonText + broken };
  }
  if (mode === "SMART") {
    return { level, title: "תקלה לא דחופה", text: broken.trim() };
  }
  return { level, title: titles[reason] ?? "חוזרים לשגרה", text: reasonText + broken };
}

function listNames(names) {
  const shown = names.slice(0, MAX_NAMES).join(", ");
  const rest = names.length - MAX_NAMES;
  return rest > 0 ? `${shown} ועוד ${rest}` : shown;
}

export function describeLight(mode, smartInSeconds) {
  if (mode === "SMART") return "הרמזור פועל לפי החיישנים";
  if (smartInSeconds === null) return "הרמזור פועל לפי טיימר קבוע";
  return `הרמזור פועל לפי טיימר, וחוזר לחיישנים בעוד ${duration(smartInSeconds)}`;
}

export function describeHeartbeat(seconds) {
  if (seconds === null) return "לא שידר מאז עליית השרת";
  return seconds < 3 ? "משדר עכשיו" : `שידר לפני ${duration(seconds)}`;
}

function duration(seconds) {
  const whole = Math.ceil(seconds);
  if (whole <= 1) return "שנייה";
  if (whole < 120) return `${whole} שניות`;
  const minutes = Math.floor(whole / 60);
  if (minutes < 120) return `${minutes} דקות`;
  const hours = Math.floor(minutes / 60);
  return hours < 48 ? `${hours} שעות` : `${Math.floor(hours / 24)} ימים`;
}

// --- Filtering and sorting ---

export function matchesState(sensor, state) {
  if (state === "ALL") return true;
  return state === "UNHEALTHY" ? !sensor.healthy : sensor.state === state;
}

export function filterSensors(sensors, { state, type, name }) {
  const wanted = name.trim().toLowerCase();
  return sensors.filter(
    (sensor) =>
      matchesState(sensor, state) &&
      (type === "" || sensor.type === type) &&
      [sensor.name, sensor.sensor_id].some((text) => text.toLowerCase().includes(wanted)),
  );
}

export function sortSensors(sensors, order) {
  const byName = (a, b) =>
    a.name.localeCompare(b.name, "en", { numeric: true });
  const orders = {
    severity: (a, b) => urgency(a) - urgency(b) || byName(a, b),
    name: byName,
    type: (a, b) => a.type.localeCompare(b.type, "he") || byName(a, b),
  };
  return sensors.toSorted(orders[order]);
}

/** Broken critical sensors, then other broken ones, then healthy ones. */
function urgency(sensor) {
  const state = MOST_URGENT_FIRST.indexOf(sensor.state); // Unrecognised: -1, first.
  return (sensor.healthy ? 100 : 0) + (sensor.is_critical ? 0 : 10) + state;
}

// --- Icons ---

const ICON_WORDS = [
  ["camera", /camera|\bcam|מצלמ/i],
  ["radar", /radar|lidar|מכ.?ם|ר[אד]{1,2}ר/i],
  ["loop", /loop|detector|גלאי/i],
  ["button", /button|\bped|לחצן|כפתור/i],
  ["weather", /weather|מזג|טמפ/i],
  ["light", /light|רמזור/i],
];

/** Types are free text, so the kind is guessed: first by type, then by id. */
export function iconKind(type, id = "") {
  const find = (text) => ICON_WORDS.find(([, words]) => words.test(text))?.[0];
  return find(type) ?? find(id) ?? "other";
}

// --- Event log ---

export const EVENTS = {
  SENSOR_STATE_CHANGED: "שינוי במצב חיישן",
  ALERT_RAISED: "התראה נפתחה",
  ALERT_ACKNOWLEDGED: "התראה אושרה",
  ALERT_RESOLVED: "התראה נסגרה",
  MODE_CHANGED: "שינוי ברמזור",
  SENSOR_REGISTERED: "חיישן נרשם",
  SENSOR_UPDATED: "חיישן נערך",
  SENSOR_REMOVED: "חיישן הוסר",
  SETTINGS_CHANGED: "הגדרות השתנו",
  SERVER_STARTED: "השרת עלה",
  CLOCK_JUMPED: "קפיצה בשעון",
};
const FIELDS = {
  name: "שם",
  type: "סוג",
  is_critical: "קריטי",
  stale_after_s: "שניות עד שחיישן נחשב שותק",
  flap_transitions: "ניתוקים וחיבורים עד שחיישן נחשב מתנדנד",
  flap_window_s: "חלון הזמן לספירת ניתוקים (שניות)",
  emergency_unhealthy_ratio: "אחוז לא תקינים לחירום",
  emergency_unhealthy_count: "מספר לא תקינים לחירום",
  recovery_healthy_ratio: "אחוז תקינים לחזרה",
  recovery_hold_s: "שניות יציבות לפני חזרה",
  fault_clear_after_s: "שניות עד סגירת התראה",
};

/** One line of the log. `level` is empty when it is neither good nor bad. */
export function describeEvent({ type, details }, nameOf = (id) => id) {
  switch (type) {
    case "SENSOR_STATE_CHANGED": {
      const [before, after] = [details.previous, details.state];
      const text = `מ${quoted(STATES[before] ?? before)} ל${quoted(STATES[after] ?? after)}`;
      return { level: after === "ONLINE" ? "ok" : "warning", text };
    }
    case "ALERT_RAISED":
      return { level: "warning", text: describeFault(details) };
    case "ALERT_ACKNOWLEDGED":
      return { level: "", text: describeFault(details) };
    case "ALERT_RESOLVED":
      return { level: "ok", text: describeFault(details) };
    case "MODE_CHANGED": {
      const { mode, reason, unhealthy_sensor_ids: ids } = details;
      const broken = ids.length ? ` לא תקינים: ${listNames(ids.map(nameOf))}.` : "";
      const title = mode === "SMART" ? "חזרה לפעולה לפי החיישנים." : "מעבר לטיימר.";
      const text = `${title} ${REASONS[reason] ?? reason}${broken}`;
      return { level: decisionLevel(mode, reason, 0), text };
    }
    case "SENSOR_REGISTERED":
      return { level: "", text: `${details.type}${details.is_critical ? ", קריטי" : ""}` };
    case "SENSOR_UPDATED":
    case "SETTINGS_CHANGED":
      return { level: "", text: describeChanges(details.changes) };
    case "CLOCK_JUMPED":
      return { level: "warning", text: `שעון המחשב קפץ ב-${details.jump_seconds} שניות` };
    default:
      return { level: "", text: "" };
  }
}

const quoted = (text) => `"${text}"`;

function describeFault({ fault_code: code, fault_message: message }) {
  const title = FAULTS[code] ?? code;
  return message ? `${title}: ${message}` : title;
}

function describeChanges(changes) {
  const show = (name, value) => {
    if (value === null) return "ללא";
    if (typeof value === "boolean") return value ? "כן" : "לא";
    return name.endsWith("_ratio") ? `${Math.round(value * 1000) / 10}%` : String(value);
  };
  return Object.entries(changes)
    .map(([name, [before, after]]) => {
      const values = `מ${quoted(show(name, before))} ל${quoted(show(name, after))}`;
      return `${FIELDS[name] ?? name}: ${values}`;
    })
    .join("; ");
}

// --- Settings ---

export const SETTING_PROBLEMS = {
  OUT_OF_RANGE: "הערך המסומן מחוץ לטווח המותר.",
  RECOVERY_TOO_LOW:
    "אחוז התקינים לחזרה נמוך מדי. יחד עם אחוז הלא תקינים לחירום הוא צריך לעבור 100%, " +
    "אחרת הצומת יכול להתאים לשני המצבים בו-זמנית.",
  FLAP_WINDOW_TOO_SHORT:
    "חלון הזמן לזיהוי נדנוד קצר מדי, ולכן נדנוד לא יזוהה לעולם. " +
    "הגדילו אותו, או הקטינו את מספר הניתוקים או את זמן השתיקה.",
  STALE_TOO_SHORT: "זמן השתיקה צריך להיות ארוך משנייה, אחרת חיישן תקין ייחשב שותק.",
};

export function sensorsInRatio(ratio, total, kind) {
  if (!total || !(ratio > 0 && ratio <= 1)) return "";
  const count = Math.ceil(ratio * total - 1e-9);
  return `כרגע: ${count} ${kind} מתוך ${total} חיישנים.`;
}
