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

export function describeJunction({ mode, reason, unhealthy_sensor_ids: unhealthy }) {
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
      sensor.sensor_id.toLowerCase().includes(wanted),
  );
}

export function sortSensors(sensors, order) {
  const byName = (a, b) =>
    a.sensor_id.localeCompare(b.sensor_id, "en", { numeric: true });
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
