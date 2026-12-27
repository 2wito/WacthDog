"""The acceptance scenarios from the design, through the public API only."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.fakes import FakeClock, make_settings
from tests.server import ADMIN, SENSOR, Server

CRITICAL = "cam-main"
REGULAR = [f"sensor-{number}" for number in range(1, 10)]
ALL = [CRITICAL, *REGULAR]
HEARTBEAT_EVERY_S = 3


class Junction(Server):
    def send(self, sensor_id, **body):
        response = self.client.post(
            f"/api/v1/sensors/{sensor_id}/heartbeats",
            json={"status": "OK"} | body,
            headers=SENSOR,
        )
        assert response.status_code == 202

    def live(self, seconds, sensor_ids, faulty=()):
        """Let time pass while the given sensors keep sending."""
        for second in range(seconds):
            if second % HEARTBEAT_EVERY_S == 0:
                for sensor_id in sensor_ids:
                    self.send(sensor_id)
                for sensor_id in faulty:
                    self.send(sensor_id, status="FAULT", fault_code="NO_IMAGE")
            self.run(1)

    def mode(self):
        return self.decision()["mode"]

    def state(self, sensor_id):
        sensors = self.client.get("/api/v1/sensors/health", headers=SENSOR).json()
        return next(s["state"] for s in sensors if s["sensor_id"] == sensor_id)

    def alerts(self):
        return self.client.get("/api/v1/alerts", headers=SENSOR).json()


@pytest.fixture
def junction(tmp_path):
    clock = FakeClock(datetime(2026, 1, 1, tzinfo=UTC))
    settings = make_settings(database_path=str(tmp_path / "test.db"))
    with TestClient(create_app(settings, clock)) as client:
        for sensor_id in ALL:
            body = {
                "id": sensor_id,
                "type": "camera",
                "is_critical": sensor_id == CRITICAL,
            }
            created = client.post("/api/v1/sensors", json=body, headers=ADMIN)
            assert created.status_code == 201
        junction = Junction(client, clock)
        junction.live(59, ALL)
        assert junction.mode() == "FIXED_TIME"
        junction.live(3, ALL)
        assert junction.mode() == "SMART"
        yield junction


def test_three_regular_sensors_may_fail(junction):
    junction.live(30, ALL[:7])

    decision = junction.decision()
    assert decision["mode"] == "SMART"
    assert decision["unhealthy_sensor_ids"] == ALL[7:]


def test_critical_sensor_failure_and_recovery(junction):
    junction.live(9, REGULAR)
    decision = junction.decision()
    assert decision["mode"] == "FIXED_TIME"
    assert decision["reason"] == "CRITICAL_SENSOR_UNHEALTHY"

    junction.live(57, ALL)
    assert junction.mode() == "FIXED_TIME"
    junction.live(6, ALL)
    assert junction.mode() == "SMART"

    junction.client.portal.call(junction.container.writer.flush)
    history = junction.client.get("/api/v1/junction/decisions", headers=ADMIN).json()
    assert [record["mode"] for record in history[:3]] == [
        "SMART",
        "FIXED_TIME",
        "SMART",
    ]


def test_network_loss_of_half_the_sensors(junction):
    junction.live(9, ALL[:5])

    assert junction.decision()["reason"] == "MAJORITY_UNHEALTHY"


def test_broken_camera_that_still_sends_heartbeats(junction):
    junction.live(3, REGULAR, faulty=[CRITICAL])
    [alert] = junction.alerts()
    assert (alert["sensor_id"], alert["needs_attention"]) == (CRITICAL, True)
    assert junction.mode() == "FIXED_TIME"

    url = f"/api/v1/alerts/{alert['id']}/acknowledge"
    assert junction.client.post(url, headers=ADMIN).status_code == 200
    junction.live(9, REGULAR, faulty=[CRITICAL])

    # Silenced, but still broken.
    [alert] = junction.alerts()
    assert alert["needs_attention"] is False
    assert junction.state(CRITICAL) == "FAULTY"
    assert junction.mode() == "FIXED_TIME"

    junction.live(66, ALL)
    assert junction.alerts() == []
    assert junction.mode() == "SMART"


def test_loose_cable_does_not_make_the_junction_flap(junction):
    modes = set()
    for _ in range(5):
        junction.live(9, REGULAR)
        junction.live(3, ALL)
        modes.add(junction.mode())

    assert modes == {"FIXED_TIME"}
    assert junction.state(CRITICAL) == "FLAPPING"


def test_countdown_to_smart_and_last_heartbeat(junction):
    assert junction.decision()["smart_in_seconds"] is None  # Already smart.
    junction.live(10, REGULAR)
    junction.live(11, ALL)
    counting = junction.decision()["smart_in_seconds"]
    assert 0 < counting < 60

    junction.live(20, ALL)
    assert junction.decision()["smart_in_seconds"] == counting - 20

    junction.live(10, REGULAR)  # The critical sensor fails, so nothing counts.
    assert junction.decision()["smart_in_seconds"] is None
    sensors = junction.client.get("/api/v1/sensors/health", headers=SENSOR).json()
    critical = next(s for s in sensors if s["sensor_id"] == CRITICAL)
    assert critical["seconds_since_heartbeat"] >= 10

    junction.live(90, ALL)
    decision = junction.decision()
    assert (decision["mode"], decision["smart_in_seconds"]) == ("SMART", None)
