import { $, setText } from "./dom.js";

export const TIMEOUT_MS = 2500;
const KEY_STORAGE = "watchdog-key";

/** What every part of the page needs. A null key means not signed in. */
export const state = {
  key: sessionStorage.getItem(KEY_STORAGE),
  sensors: [], // The latest answer, before filtering.
};

export function saveKey(key) {
  state.key = key;
  if (key) sessionStorage.setItem(KEY_STORAGE, key);
  else sessionStorage.removeItem(KEY_STORAGE);
}

/** The display name, or the id of a sensor that was removed. */
export function nameOf(sensorId) {
  const sensor = state.sensors.find((item) => item.sensor_id === sensorId);
  return sensor?.name ?? sensorId;
}

export class ApiError extends Error {
  constructor(status, body) {
    super(`HTTP ${status}`);
    this.status = status;
    this.body = body;
  }
}

export async function call(method, path, body) {
  const response = await fetch(`/api/v1${path}`, {
    method,
    headers: { "X-API-Key": state.key ?? "", "Content-Type": "application/json" },
    body: body && JSON.stringify(body),
    signal: AbortSignal.timeout(TIMEOUT_MS),
    cache: "no-store",
  });
  if (!response.ok) {
    throw new ApiError(response.status, await response.json().catch(() => ({})));
  }
  return response.status === 204 ? null : response.json();
}

export function explain(error) {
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
export async function act(button, success, action, errorNode, describe = explain) {
  const error = errorNode ?? $("notice");
  button.disabled = true;
  setText($("notice"), "");
  setText(error, "");
  try {
    await action();
    setText($("notice"), success);
    return true;
  } catch (problem) {
    setText(error, describe(problem));
    return false;
  } finally {
    button.disabled = false;
  }
}
