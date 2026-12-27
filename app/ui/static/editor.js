// The dialog for one sensor.

import { act, call, explain, state } from "./api.js";
import { $, confirmTwice, setText } from "./dom.js";

let sensorId = null;
let resetRemove = () => {};
const url = () => `/sensors/${encodeURIComponent(sensorId)}`;

export function openEditor(id) {
  const sensor = state.sensors.find((item) => item.sensor_id === id);
  if (!sensor) return;
  sensorId = id;
  setText($("edit-id"), id);
  $("edit-name").value = sensor.name;
  $("edit-type").value = sensor.type;
  $("edit-critical").checked = sensor.is_critical;
  setText($("edit-error"), "");
  resetRemove();
  $("editor").showModal();
}

/** `showLog(id)` opens the log of a sensor; `changed()` reloads the list. */
export function startEditor(showLog, changed) {
  const describe = (error) =>
    error.status === 422
      ? "השם או הסוג לא תקינים: עד 64 תווים, והסוג לא ריק."
      : explain(error);
  const finish = async (button, success, action) => {
    const worked = await act(button, success, action, $("edit-error"), describe);
    if (!worked) return;
    $("editor").close();
    changed();
  };
  $("edit-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const changes = {
      name: $("edit-name").value.trim(),
      type: $("edit-type").value.trim(),
      is_critical: $("edit-critical").checked,
    };
    finish($("edit-save"), `${changes.name || sensorId} עודכן.`, () =>
      call("PATCH", url(), changes),
    );
  });
  resetRemove = confirmTwice($("edit-remove"), "להסיר? לחצו שוב", () =>
    finish($("edit-remove"), `${sensorId} הוסר.`, () => call("DELETE", url())),
  );
  $("edit-cancel").addEventListener("click", () => $("editor").close());
  $("edit-log").addEventListener("click", () => {
    $("editor").close();
    showLog(sensorId);
  });
}
