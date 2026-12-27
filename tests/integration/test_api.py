import inspect
from datetime import UTC, datetime

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.main import create_app
from tests.fakes import ADMIN_KEY, SENSOR_KEY, FakeClock, make_settings

START = datetime(2026, 1, 1, tzinfo=UTC)
ADMIN = {"X-API-Key": ADMIN_KEY}
SENSOR = {"X-API-Key": SENSOR_KEY}
CAMERA = {"id": "cam-1", "type": "camera", "is_critical": True}
HEARTBEATS = "/api/v1/sensors/cam-1/heartbeats"


@pytest.fixture
def clock():
    return FakeClock(START)


@pytest.fixture
def client(tmp_path, clock):
    settings = make_settings(database_path=str(tmp_path / "test.db"))
    with TestClient(create_app(settings, clock)) as client:
        yield client


@pytest.fixture
def camera(client):
    assert client.post("/api/v1/sensors", json=CAMERA, headers=ADMIN).status_code == 201


def beat(client, **body):
    return client.post(HEARTBEATS, json={"status": "OK"} | body, headers=SENSOR)


def break_storage(client):
    client.app.state.container.database.close()


# --- Access ---

ADMIN_ROUTES = [
    ("POST", "/api/v1/sensors"),
    ("DELETE", "/api/v1/sensors/cam-1"),
    ("PATCH", "/api/v1/sensors/cam-1"),
    ("PATCH", "/api/v1/settings"),
    ("DELETE", "/api/v1/settings"),
    ("POST", "/api/v1/alerts/a1/acknowledge"),
]
READ_ROUTES = [
    ("GET", "/api/v1/sensors/health"),
    ("GET", "/api/v1/alerts"),
    ("GET", "/api/v1/junction/decision"),
    ("GET", "/api/v1/junction/decisions"),
    ("GET", "/api/v1/events"),
    ("GET", "/api/v1/events/sensor-ids"),
    ("GET", "/api/v1/settings"),
]


@pytest.mark.parametrize(
    ("method", "path"), [*ADMIN_ROUTES, *READ_ROUTES, ("POST", HEARTBEATS)]
)
@pytest.mark.parametrize("key", [None, "", "wrong", ADMIN_KEY + "x", "é"])
def test_every_route_needs_a_valid_key(client, method, path, key):
    headers = {} if key is None else {"X-API-Key": key.encode("latin-1")}

    assert client.request(method, path, headers=headers).status_code == 401


@pytest.mark.parametrize(("method", "path"), ADMIN_ROUTES)
def test_sensor_key_cannot_manage(client, method, path):
    assert client.request(method, path, headers=SENSOR).status_code == 401


def test_admin_key_cannot_send_heartbeats(client, camera):
    body = {"status": "OK"}
    assert client.post(HEARTBEATS, json=body, headers=ADMIN).status_code == 401


@pytest.mark.parametrize("path", [path for _, path in READ_ROUTES])
@pytest.mark.parametrize("headers", [ADMIN, SENSOR])
def test_both_keys_can_read(client, path, headers):
    assert client.get(path, headers=headers).status_code == 200


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "anything"}, SENSOR])
def test_open_access_allows_everyone_when_enabled(tmp_path, headers, caplog):
    database = str(tmp_path / "test.db")
    settings = make_settings(database_path=database, open_access=True)
    with TestClient(create_app(settings, FakeClock(START))) as client:
        for method, path in READ_ROUTES:
            assert client.request(method, path, headers=headers).status_code == 200
        created = client.post("/api/v1/sensors", json=CAMERA, headers=headers)
        assert created.status_code == 201
        accepted = client.post(HEARTBEATS, json={"status": "OK"}, headers=headers)
        assert accepted.status_code == 202
        removed = client.delete("/api/v1/sensors/cam-1", headers=headers)
        assert removed.status_code == 204
    assert "OPEN ACCESS" in caplog.text


def test_open_access_is_off_by_default():
    assert make_settings().open_access is False


def test_no_route_was_left_unprotected(client):
    unprotected = {
        path
        for path, operations in client.get("/openapi.json").json()["paths"].items()
        for operation in operations.values()
        if "security" not in operation
    }

    assert unprotected == {"/health"}


def test_health_is_public(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "seconds_since_evaluation": 0.0,
        "lost_writes": 0,
        "clock_anomalies": 0,
    }


# --- Sensors ---


def test_register_and_remove(client):
    created = client.post("/api/v1/sensors", json=CAMERA, headers=ADMIN)
    assert created.status_code == 201
    assert created.json() == CAMERA | {"name": "cam-1"}
    duplicate = client.post("/api/v1/sensors", json=CAMERA, headers=ADMIN)
    assert duplicate.status_code == 409

    [health] = client.get("/api/v1/sensors/health", headers=ADMIN).json()
    assert health == {
        "sensor_id": "cam-1",
        "name": "cam-1",
        "type": "camera",
        "is_critical": True,
        "state": "UNKNOWN",
        "healthy": False,
        "seconds_since_heartbeat": None,
    }

    removed = client.delete("/api/v1/sensors/cam-1", headers=ADMIN)
    assert (removed.status_code, removed.content) == (204, b"")
    assert client.delete("/api/v1/sensors/cam-1", headers=ADMIN).status_code == 404
    assert beat(client).status_code == 404


@pytest.mark.parametrize(
    "change",
    [
        {"id": ""},
        {"id": "a/b"},
        {"id": "x" * 65},
        {"id": 5},
        {"type": " "},
        {"type": "a\nb"},
        {"is_critical": "maybe"},
        {"is_critical": 1},
        # A typo must not silently create a sensor that is not critical.
        {"is_critcal": True},
    ],
)
def test_invalid_sensor_is_rejected(client, change):
    response = client.post("/api/v1/sensors", json=CAMERA | change, headers=ADMIN)

    assert response.status_code == 422
    assert client.get("/api/v1/sensors/health", headers=ADMIN).json() == []


# --- Heartbeats ---


def test_heartbeat_makes_the_sensor_online(client, camera):
    response = beat(client, sent_at="1999-01-01T02:00:00+02:00", metrics={"t": 40})

    assert response.status_code == 202
    assert response.json() == {
        "sensor_id": "cam-1",
        "received_at": "2026-01-01T00:00:00Z",
    }
    [health] = client.get("/api/v1/sensors/health", headers=SENSOR).json()
    assert (health["state"], health["healthy"]) == ("ONLINE", True)


@pytest.mark.parametrize(
    "body",
    [
        "",
        "not json",
        "[]",
        "{}",
        "[" * 10_000,
        '{"status": "BROKEN"}',
        '{"status": null}',
        '{"status": "OK", "sent_at": "2026-01-01T00:00:00"}',
        '{"status": "OK", "sent_at": "0001-01-01T00:00:00+02:00"}',
        '{"status": "OK", "sent_at": "9999-12-31T23:59:59-02:00"}',
        '{"status": "OK", "metrics": {"t": NaN}}',
        '{"status": "OK", "metrics": {"t": Infinity}}',
        '{"status": "OK", "metrics": {"t": 1e999}}',
        '{"status": "OK", "metrics": {"t": 1' + "0" * 400 + "}}",
        '{"status": "OK", "metrics": {"t": "40"}}',
        '{"status": "OK", "metrics": {"t": true}}',
        '{"status": "OK", "metrics": {"": 1}}',
        '{"status": "\\ud800"}',
        '{"status": "OK", "metrics": {"\\ud800": "x"}}',
    ],
)
def test_invalid_heartbeat_is_a_client_error(client, camera, body):
    headers = SENSOR | {"Content-Type": "application/json"}
    response = client.post(HEARTBEATS, content=body, headers=headers)

    assert response.status_code in {400, 422}
    [health] = client.get("/api/v1/sensors/health", headers=SENSOR).json()
    assert health["state"] == "UNKNOWN"


def test_validation_errors_do_not_echo_the_input(client, camera):
    response = beat(client, status="secret-value")

    assert response.status_code == 422
    assert "secret-value" not in response.text
    assert response.json()["detail"][0]["loc"] == ["body", "status"]


def test_unknown_field_does_not_lose_a_fault(client, camera):
    assert beat(client, status="FAULT", firmware="2.0").status_code == 202
    assert len(client.get("/api/v1/alerts", headers=ADMIN).json()) == 1


def test_too_many_heartbeats(client, camera, clock):
    assert [beat(client).status_code for _ in range(10)] == [202] * 10

    response = beat(client)
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "1"

    clock.advance(1)
    assert beat(client).status_code == 202


def oversized_chunks():
    for _ in range(100):
        yield b"x" * 1000


@pytest.mark.parametrize("content", [b"x" * 100_000, oversized_chunks()])
def test_large_body_is_rejected(client, camera, content):
    response = client.post(HEARTBEATS, content=content, headers=SENSOR)

    assert response.status_code == 413


# --- Alerts ---


def test_alert_can_be_acknowledged_repeatedly(client, camera, clock):
    beat(client, status="FAULT", fault_code="NO_IMAGE", fault_message="<b>dark</b>")
    [alert] = client.get("/api/v1/alerts", headers=ADMIN).json()
    assert alert["needs_attention"] is True
    assert alert["fault_code"] == "NO_IMAGE"
    assert alert["fault_message"] == "<b>dark</b>"

    url = f"/api/v1/alerts/{alert['id']}/acknowledge"
    first = client.post(url, headers=ADMIN)
    clock.advance(5)
    second = client.post(url, headers=ADMIN)

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert first.json()["needs_attention"] is False
    [health] = client.get("/api/v1/sensors/health", headers=ADMIN).json()
    assert health["state"] in {"FAULTY", "STALE"}


def test_unknown_alert(client):
    response = client.post("/api/v1/alerts/missing/acknowledge", headers=ADMIN)

    assert response.status_code == 404


# --- Junction ---


def test_decision_is_safe_by_default(client):
    response = client.get("/api/v1/junction/decision", headers=SENSOR)

    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "mode": "FIXED_TIME",
        "reason": "NO_SENSORS",
        "unhealthy_sensor_ids": [],
        "decided_at": "2026-01-01T00:00:00Z",
        "valid_for_seconds": 3.0,
        "smart_in_seconds": None,
    }


def test_decision_history(client):
    client.portal.call(client.app.state.container.writer.flush)

    [record] = client.get("/api/v1/junction/decisions", headers=ADMIN).json()

    assert (record["mode"], record["reason"]) == ("FIXED_TIME", "NO_SENSORS")


@pytest.mark.parametrize("limit", ["0", "-1", "1001", "abc", "9" * 30])
def test_history_limit_is_validated(client, limit):
    url = f"/api/v1/junction/decisions?limit={limit}"

    assert client.get(url, headers=ADMIN).status_code == 422


# --- Failures and structure ---


def test_storage_outage(client, camera):
    break_storage(client)

    other = CAMERA | {"id": "cam-2"}
    failed = client.post("/api/v1/sensors", json=other, headers=ADMIN)
    assert failed.status_code == 503
    assert "closed" not in failed.text  # No internal details.
    assert client.delete("/api/v1/sensors/cam-1", headers=ADMIN).status_code == 503
    history = client.get("/api/v1/junction/decisions", headers=ADMIN)
    assert history.status_code == 503
    # Monitoring itself goes on.
    assert beat(client).status_code == 202
    decision = client.get("/api/v1/junction/decision", headers=ADMIN)
    assert decision.status_code == 200


def test_restart_keeps_sensors_and_acknowledgements(tmp_path):
    settings = make_settings(database_path=str(tmp_path / "test.db"))
    with TestClient(create_app(settings, FakeClock(START))) as before:
        before.post("/api/v1/sensors", json=CAMERA, headers=ADMIN)
        beat(before, status="FAULT")
        [alert] = before.get("/api/v1/alerts", headers=ADMIN).json()
        before.post(f"/api/v1/alerts/{alert['id']}/acknowledge", headers=ADMIN)

    with TestClient(create_app(settings, FakeClock(START))) as after:
        [restored] = after.get("/api/v1/alerts", headers=ADMIN).json()
        assert restored["id"] == alert["id"]
        assert restored["needs_attention"] is False
        [health] = after.get("/api/v1/sensors/health", headers=ADMIN).json()
        assert health["state"] == "UNKNOWN"


def test_all_endpoints_run_on_the_event_loop():
    """A sync endpoint would run in a thread and race with live state."""
    from app.modules.alerts.adapters import api as alerts
    from app.modules.events.adapters import api as events
    from app.modules.health.adapters import api as health
    from app.modules.junction.adapters import api as junction
    from app.modules.telemetry.adapters import api as telemetry
    from app.modules.thresholds.adapters import api as thresholds
    from app.shared.api_security import ApiKeys

    keys = ApiKeys(ADMIN_KEY, SENSOR_KEY)
    routers = [
        telemetry.create_router(None, keys),
        health.create_router(None, None, keys),
        alerts.create_router(None, keys),
        junction.create_router(None, keys),
        events.create_router(None, keys),
        thresholds.create_router(None, keys),
    ]
    routes = [r for router in routers for r in router.routes if isinstance(r, APIRoute)]

    assert len(routes) == 14
    for route in routes:
        assert inspect.iscoroutinefunction(route.endpoint), route.path
        for dependency in route.dependant.dependencies:
            assert inspect.iscoroutinefunction(dependency.call), route.path
