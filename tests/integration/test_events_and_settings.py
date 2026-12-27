"""Sensor editing, the event log and changeable settings, through the API."""

import json
import sqlite3
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.shared.database import INITIAL_SCHEMA, Database
from app.shared.errors import StorageUnavailable
from app.shared.events import EventType
from tests.fakes import FakeClock, make_settings
from tests.server import ADMIN, SENSOR, Server

START = datetime(2026, 1, 1, tzinfo=UTC)
IDS = [f"s-{number}" for number in range(1, 11)]


class App(Server):
    def request(self, method, path, body=None, status=200):
        url = f"/api/v1{path}"
        response = self.client.request(method, url, json=body, headers=ADMIN)
        assert response.status_code == status, response.text
        return response.json() if response.content else None

    def register(self, *ids, **body):
        for id_ in ids:
            self.request("POST", "/sensors", {"id": id_, "type": "camera"} | body, 201)

    def sensor(self, sensor_id):
        sensors = self.request("GET", "/sensors/health")
        return next(s for s in sensors if s["sensor_id"] == sensor_id)

    def events(self, query=""):
        self.client.portal.call(self.container.writer.flush)
        return self.request("GET", f"/events{query}")["events"]

    def types(self, query=""):
        return [event["type"] for event in self.events(query)]


@pytest.fixture
def path(tmp_path):
    return str(tmp_path / "test.db")


def start(path, clock=None, **settings):
    clock = clock or FakeClock(START)
    client = TestClient(
        create_app(make_settings(database_path=path, **settings), clock)
    )
    return client, clock


@pytest.fixture
def app(path):
    client, clock = start(path)
    with client:
        yield App(client, clock)


# --- Editing a sensor ---


def test_edit_keeps_id_health_and_survives_restart(path):
    client, clock = start(path)
    with client:
        app = App(client, clock)
        app.register("cam-1")
        app.run(2, "cam-1")
        changes = {"name": "מצלמה צפונית", "is_critical": True}
        updated = app.request("PATCH", "/sensors/cam-1", changes)
        assert updated == {"id": "cam-1", "type": "camera"} | changes
        assert app.sensor("cam-1")["state"] == "ONLINE"

        [event] = app.events("?type=SENSOR_UPDATED")
        assert event["details"]["changes"] == {
            "name": ["cam-1", "מצלמה צפונית"],
            "is_critical": [False, True],
        }
    client, clock = start(path, clock)
    with client:
        restarted = App(client, clock).sensor("cam-1")
        assert (restarted["name"], restarted["is_critical"]) == ("מצלמה צפונית", True)


def test_making_a_silent_sensor_critical_is_an_emergency_at_once(app):
    app.register(*IDS)
    app.run(62, *IDS)
    app.run(10, *IDS[1:])
    assert app.decision()["mode"] == "SMART"

    app.request("PATCH", f"/sensors/{IDS[0]}", {"is_critical": True})
    app.run(1, *IDS[1:])

    assert app.decision()["reason"] == "CRITICAL_SENSOR_UNHEALTHY"


def test_empty_name_returns_to_the_id_and_no_change_is_not_logged(app):
    app.register("cam-1", name="North")
    assert app.request("PATCH", "/sensors/cam-1", {"name": " "})["name"] == "cam-1"
    app.request("PATCH", "/sensors/cam-1", {"name": "cam-1"})
    app.request("PATCH", "/sensors/cam-1", {})

    assert app.types("?type=SENSOR_UPDATED") == ["SENSOR_UPDATED"]


@pytest.mark.parametrize(
    "body",
    [{"id": "x"}, {"name": "a\nb"}, {"name": "x" * 65}, {"type": ""}, {"type": " "}]
    + [{"is_critical": "yes"}, {"critical": True}, {"name": 5}, []],
)
def test_invalid_edit_changes_nothing(app, body):
    app.register("cam-1")
    before = app.sensor("cam-1")

    app.request("PATCH", "/sensors/cam-1", body, status=422)

    assert app.sensor("cam-1") == before
    app.request("PATCH", "/sensors/missing", {"name": "x"}, status=404)


# --- Event log ---


def test_the_life_of_a_sensor_is_logged(app):
    app.register("cam-1")
    app.run(1, "cam-1")
    fault = {"status": "FAULT", "fault_code": "NO_IMAGE", "fault_message": "<b>dark"}
    url = "/api/v1/sensors/cam-1/heartbeats"
    app.client.post(url, json=fault, headers=SENSOR)
    app.run(1)
    [alert] = app.request("GET", "/alerts")
    for _ in range(2):  # Repeating it is harmless and logged once.
        app.request("POST", f"/alerts/{alert['id']}/acknowledge")
    app.request("DELETE", "/sensors/cam-1", status=204)

    assert app.types("?sensor_id=cam-1") == [
        "SENSOR_REMOVED",
        "ALERT_RESOLVED",
        "ALERT_ACKNOWLEDGED",
        "SENSOR_STATE_CHANGED",
        "ALERT_RAISED",
        "SENSOR_STATE_CHANGED",
        "SENSOR_REGISTERED",
    ]
    [raised] = app.events("?type=ALERT_RAISED")
    assert raised["details"] == {"fault_code": "NO_IMAGE", "fault_message": "<b>dark"}
    assert app.request("GET", "/events/sensor-ids") == ["cam-1"]
    assert app.types("?type=SERVER_STARTED&type=MODE_CHANGED") == [
        "MODE_CHANGED",
        "SERVER_STARTED",
    ]


def test_filter_by_time(app):
    app.register("a")
    app.clock.advance(60)
    app.register("b")
    app.clock.advance(60)
    app.register("c")

    def registered(query):
        events = app.events(f"?type=SENSOR_REGISTERED&{query}")
        return [event["sensor_id"] for event in events]

    assert registered("since=2026-01-01T00:01:00Z") == ["c", "b"]
    assert registered("until=2026-01-01T00:01:00Z") == ["a"]
    # The same minute, written in another timezone.
    between = "since=2026-01-01T02:01:00%2B02:00&until=2026-01-01T02:02:00%2B02:00"
    assert registered(between) == ["b"]


def test_pages_hold_every_event_once(app):
    app.register(*IDS)
    app.events()
    seen, before = [], ""
    while True:
        url = f"/events?type=SENSOR_REGISTERED&limit=4{before}"
        page = app.request("GET", url)
        seen += [event["sensor_id"] for event in page["events"]]
        if page["next_before_id"] is None:
            break
        before = f"&before_id={page['next_before_id']}"

    assert seen == IDS[::-1]


@pytest.mark.parametrize(
    "query",
    ["limit=0", "limit=501", "type=NOPE", "since=2026-01-01T00:00:00", "since=x"]
    + ["before_id=0", f"before_id={2**63}", "sensor_id=" + "x" * 65]
    + ["since=0001-01-01T00:00:00%2B10:00"],
)
def test_invalid_event_query(app, query):
    app.request("GET", f"/events?{query}", status=422)


def test_hostile_sensor_filter_finds_nothing(app):
    app.register("cam-1")

    assert app.events("?sensor_id=' OR 1=1 --") == []


# --- Settings ---


def test_settings_apply_at_once_and_survive_a_restart(path):
    client, clock = start(path)
    with client:
        app = App(client, clock)
        app.register("cam-1")
        app.run(1, "cam-1")
        clock.advance(7)
        assert app.sensor("cam-1")["state"] == "STALE"

        app.run(1, "cam-1")
        app.request("PATCH", "/settings", {"stale_after_s": 20})
        clock.advance(15)
        assert app.sensor("cam-1")["state"] == "ONLINE"
        [event] = app.events("?type=SETTINGS_CHANGED")
        assert event["details"] == {"changes": {"stale_after_s": [5.0, 20.0]}}

    client, clock = start(path, clock)
    with client:
        app = App(client, clock)
        settings = app.request("GET", "/settings")
        assert settings["values"]["stale_after_s"] == 20
        assert settings["defaults"]["stale_after_s"] == 5
        assert app.request("DELETE", "/settings")["values"] == settings["defaults"]
    client, clock = start(path, clock)
    with client:
        values = App(client, clock).request("GET", "/settings")["values"]
        assert values["stale_after_s"] == 5


def test_number_of_sensors_that_means_an_emergency(app):
    app.register(*IDS)
    app.run(62, *IDS)
    app.run(10, *IDS[2:])
    assert app.decision()["mode"] == "SMART"

    app.request("PATCH", "/settings", {"emergency_unhealthy_count": 2})
    app.run(1, *IDS[2:])
    assert app.decision()["reason"] == "MAJORITY_UNHEALTHY"

    app.request("PATCH", "/settings", {"emergency_unhealthy_count": None})
    app.run(62, *IDS[2:])
    assert app.decision()["mode"] == "SMART"


def test_ratio_hold_flapping_and_alert_settings_are_used(app):
    app.request(
        "PATCH",
        "/settings",
        {
            "emergency_unhealthy_ratio": 0.2,
            "recovery_healthy_ratio": 0.9,
            "recovery_hold_s": 5,
            "flap_transitions": 2,
            "fault_clear_after_s": 3,
        },
    )
    app.register(*IDS)
    app.run(7, *IDS)
    assert app.decision()["mode"] == "SMART"

    url = f"/api/v1/sensors/{IDS[0]}/heartbeats"
    app.client.post(url, json={"status": "FAULT"}, headers=SENSOR)
    app.clock.advance(1)
    app.run(5, *IDS)
    assert app.request("GET", "/alerts") == []

    app.run(7, *IDS[2:])  # Two of ten are silent: exactly 20 percent.
    assert app.decision()["reason"] == "MAJORITY_UNHEALTHY"
    app.run(1, *IDS)
    assert app.sensor(IDS[0])["state"] == "FLAPPING"


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"stale_after_s": 0}, "OUT_OF_RANGE"),
        ({"stale_after_s": 1e300}, "OUT_OF_RANGE"),
        ({"flap_transitions": 1}, "OUT_OF_RANGE"),
        ({"emergency_unhealthy_count": 0}, "OUT_OF_RANGE"),
        ({"emergency_unhealthy_ratio": 0.2}, "RECOVERY_TOO_LOW"),
        ({"flap_window_s": 5}, "FLAP_WINDOW_TOO_SHORT"),
        ({"stale_after_s": 1}, "STALE_TOO_SHORT"),
    ],
)
def test_unsafe_settings_are_refused(app, changes, problem):
    before = app.request("GET", "/settings")
    both = {"recovery_hold_s": 30} | changes

    assert app.request("PATCH", "/settings", both, status=422)["problem"] == problem

    assert app.request("GET", "/settings") == before


@pytest.mark.parametrize(
    "body", ['{"stale_after_s": NaN}', '{"stale_after_s": null}', '{"x": 1}']
)
def test_malformed_settings_are_refused(app, body):
    response = app.client.patch(
        "/api/v1/settings",
        content=body,
        headers=ADMIN | {"Content-Type": "application/json"},
    )
    assert response.status_code == 422


def test_failed_save_changes_nothing(app):
    app.container.database.close()

    app.request("PATCH", "/settings", {"stale_after_s": 20}, status=503)

    assert app.request("GET", "/settings")["values"]["stale_after_s"] == 5


@pytest.mark.parametrize("saved", ['{"stale_after_s": 1e9}', '{"gone": 1}'])
def test_unusable_saved_settings_fall_back_to_defaults(path, saved):
    database = Database(path)
    database.execute("INSERT INTO thresholds VALUES (1, ?)", (saved,))
    database.close()
    client, clock = start(path)
    with client:
        settings = App(client, clock).request("GET", "/settings")
        assert settings["values"] == settings["defaults"]


# --- Upgrading a database from before the event log ---


def old_database(path):
    old = sqlite3.connect(path)
    old.executescript(INITIAL_SCHEMA + "PRAGMA user_version = 1;")
    at = "2025-12-31T00:00:0{}.000000+00:00"
    old.execute("INSERT INTO sensors VALUES ('cam-1', 'camera', 1)")
    old.execute(
        "INSERT INTO sensor_transitions VALUES (1, 'cam-1', 'UNKNOWN', 'ONLINE', ?)",
        (at.format(1),),
    )
    old.execute(
        "INSERT INTO alerts VALUES ('a', 'cam-1', 'NO_IMAGE', 'חושך', ?, ?, ?)",
        (at.format(2), at.format(4), at.format(5)),
    )
    old.execute(
        "INSERT INTO decisions VALUES (1, 'SMART', 'HEALTHY', '[\"x\"]', ?)",
        (at.format(3),),
    )
    old.execute("INSERT INTO clock_anomalies VALUES (1, ?, 9.5)", (at.format(6),))
    old.commit()
    old.close()


def test_upgrade_keeps_sensors_and_turns_history_into_events(path):
    old_database(path)
    client, clock = start(path)
    with client:
        app = App(client, clock)
        assert app.sensor("cam-1")["name"] == "cam-1"
        events = app.events("?until=2026-01-01T00:00:00Z")
        assert [event["type"] for event in events] == [
            "CLOCK_JUMPED",
            "ALERT_RESOLVED",
            "ALERT_ACKNOWLEDGED",
            "MODE_CHANGED",
            "ALERT_RAISED",
            "SENSOR_STATE_CHANGED",
        ]
        assert events[3]["details"]["unhealthy_sensor_ids"] == ["x"]
        assert events[4]["details"]["fault_message"] == "חושך"
        assert {event["type"] for event in app.events()} <= set(EventType)


def test_failed_upgrade_leaves_the_old_database_untouched(path):
    old_database(path)
    other = sqlite3.connect(path)
    other.execute("CREATE TABLE thresholds (x)")  # Makes the last step fail.
    other.commit()

    with pytest.raises(StorageUnavailable):
        Database(path)

    assert other.execute("PRAGMA user_version").fetchone() == (1,)
    columns = [row[1] for row in other.execute("PRAGMA table_info(sensors)")]
    other.close()
    assert "name" not in columns


def test_event_details_are_json(app):
    app.register("cam-1")
    app.events()
    [(details,)] = app.rows("SELECT details FROM events WHERE sensor_id = 'cam-1'")
    assert json.loads(details)["is_critical"] is False
