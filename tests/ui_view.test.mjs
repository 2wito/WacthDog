import assert from "node:assert/strict";
import { test } from "node:test";

import * as view from "../app/ui/static/view.js";

const sensor = (sensor_id, state, is_critical = false, type = "camera", name = sensor_id) => ({
  name, sensor_id, state, is_critical, type, healthy: state === "ONLINE",
});
const junction = (mode, reason, unhealthy_sensor_ids = []) =>
  view.describeJunction({ mode, reason, unhealthy_sensor_ids });
const ids = (sensors) => sensors.map((item) => item.sensor_id);
const NO_FILTER = { state: "ALL", type: "", name: "" };

test("everything healthy is green and never called an emergency", () => {
  const { level, title } = junction("SMART", "HEALTHY");
  assert.deepEqual([level, title], ["ok", "מצב תקין"]);
});

test("a regular failure is yellow and names the sensor", () => {
  const { level, text } = junction("SMART", "HEALTHY", ["cam-2"]);
  assert.equal(level, "warning");
  assert.match(text, /cam-2/);
});

test("waiting on the timer without a failure is yellow", () => {
  for (const reason of ["STARTUP", "RECOVERING", "NO_SENSORS"]) {
    const { level, title } = junction("FIXED_TIME", reason);
    assert.equal(level, "warning");
    assert.doesNotMatch(title, /חירום/);
  }
});

test("real emergencies and unrecognised reasons are red", () => {
  const reasons = ["CRITICAL_SENSOR_UNHEALTHY", "MAJORITY_UNHEALTHY", "WATCHDOG_STALLED"];
  for (const reason of [...reasons, "SOMETHING_NEW"]) {
    const { level, title } = junction("FIXED_TIME", reason);
    assert.deepEqual([level, title], ["emergency", "מצב חירום"]);
  }
  assert.equal(junction("NEW_MODE", "HEALTHY").level, "emergency");
});

test("long lists of names are shortened", () => {
  const { text } = junction("FIXED_TIME", "MAJORITY_UNHEALTHY", [..."abcdef"]);
  assert.match(text, /a, b, c, d ועוד 2/);
});

test("countdown and heartbeat age", () => {
  assert.match(view.describeLight("FIXED_TIME", 41.2), /42 שניות/);
  assert.doesNotMatch(view.describeLight("FIXED_TIME", null), /בעוד/);
  assert.doesNotMatch(view.describeLight("SMART", null), /טיימר/);
  assert.equal(view.describeHeartbeat(0.4), "משדר עכשיו");
  assert.equal(view.describeHeartbeat(200), "שידר לפני 3 דקות");
  assert.match(view.describeHeartbeat(null), /לא שידר/);
});

test("by default the most urgent sensors come first", () => {
  const sensors = [
    sensor("ok-regular", "ONLINE"), sensor("ok-critical", "ONLINE", true),
    sensor("unknown", "UNKNOWN"), sensor("flapping", "FLAPPING"),
    sensor("stale", "STALE"), sensor("faulty", "FAULTY"),
    sensor("critical-unknown", "UNKNOWN", true), sensor("critical-faulty", "FAULTY", true),
  ];
  assert.deepEqual(ids(view.sortSensors(sensors, "severity")), [
    "critical-faulty", "critical-unknown", "faulty", "stale", "flapping", "unknown",
    "ok-critical", "ok-regular",
  ]);
});

test("sorting by name is A to Z with numbers in order", () => {
  const sensors = ["b", "a10", "a2", "C"].map((id) => sensor(id, "ONLINE"));
  assert.deepEqual(ids(view.sortSensors(sensors, "name")), ["a2", "a10", "b", "C"]);
});

test("filters combine", () => {
  const sensors = [
    sensor("cam-1", "ONLINE"), sensor("cam-2", "STALE"),
    sensor("radar-2", "STALE", false, "radar"), sensor("cam-3", "FAULTY"),
  ];
  const filter = (change) => ids(view.filterSensors(sensors, { ...NO_FILTER, ...change }));
  assert.equal(filter({}).length, 4);
  assert.deepEqual(filter({ state: "UNHEALTHY", type: "camera" }), ["cam-2", "cam-3"]);
  assert.deepEqual(filter({ state: "STALE", name: " CAM " }), ["cam-2"]);
  assert.deepEqual(filter({ name: "nothing" }), []);
});

test("sensors are searched by name and by id, and sorted by name", () => {
  const north = sensor("cam-9", "ONLINE", false, "camera", "Alpha north");
  const sensors = [sensor("cam-1", "ONLINE"), north];
  const find = (name) => ids(view.filterSensors(sensors, { ...NO_FILTER, name }));
  assert.deepEqual([find("north"), find("CAM-9")], [["cam-9"], ["cam-9"]]);
  assert.deepEqual(ids(view.sortSensors(sensors, "name")), ["cam-9", "cam-1"]);
});

test("the icon follows the type, then the id", () => {
  const kinds = {
    "מצלמה": "camera", "Thermal Camera": "camera", "מכ״ם": "radar", "רדאר": "radar",
    "גלאי בכביש": "loop", "לחצן הולכי רגל": "button", "חיישן מזג אוויר": "weather",
    "simulated": "other",
  };
  for (const [type, kind] of Object.entries(kinds)) assert.equal(view.iconKind(type), kind);
  assert.equal(view.iconKind("simulated", "radar-2"), "radar");
});

test("events are described in words, with sensor names", () => {
  const describe = (type, details) => view.describeEvent({ type, details }, (id) => `<${id}>`);
  const change = { previous: "ONLINE", state: "STALE" };
  assert.equal(describe("SENSOR_STATE_CHANGED", change).level, "warning");
  const mode = { mode: "FIXED_TIME", reason: "MAJORITY_UNHEALTHY", unhealthy_sensor_ids: ["a"] };
  assert.equal(describe("MODE_CHANGED", mode).level, "emergency");
  assert.match(describe("MODE_CHANGED", mode).text, /<a>/);
  const changes = { emergency_unhealthy_ratio: [0.5, 0.25], emergency_unhealthy_count: [null, 3] };
  const { text } = describe("SETTINGS_CHANGED", { changes });
  assert.match(text, /"50%" ל"25%".*"ללא" ל"3"/);
  assert.deepEqual(describe("SOMETHING_NEW", {}), { level: "", text: "" });
});

test("a ratio is shown as a number of sensors", () => {
  assert.match(view.sensorsInRatio(0.5, 16, "x"), /8 x מתוך 16/);
  assert.match(view.sensorsInRatio(0.7, 10, "x"), /7 x/);
  assert.match(view.sensorsInRatio(0.51, 10, "x"), /6 x/);
  assert.equal(view.sensorsInRatio(0.5, 0, "x"), "");
  assert.equal(view.sensorsInRatio(NaN, 5, "x"), "");
});
