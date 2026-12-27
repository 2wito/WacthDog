import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.container import Container
from app.main import create_app
from app.shared.clock import TrustedClock
from app.shared.history_writer import HistoryWriter
from app.watchdog.runner import WatchdogRunner
from tests.fakes import ADMIN_KEY, SENSOR_KEY, FakeClock, FakeStorage, make_settings

START = datetime(2026, 1, 1, tzinfo=UTC)
ADMIN = {"X-API-Key": ADMIN_KEY}
SENSOR = {"X-API-Key": SENSOR_KEY}


class Server:
    """A running app whose time is moved by the test."""

    def __init__(self, client, clock):
        self.client = client
        self.clock = clock
        self.container = client.app.state.container

    def on_loop(self, function, *args):
        """Run on the server's event loop, where live state may be touched."""

        async def call():
            return function(*args)

        return self.client.portal.call(call)

    def run(self, seconds, *sensor_ids):
        def second():
            for sensor_id in sensor_ids:
                self.container.telemetry.ingest(sensor_id, "OK")
            self.clock.advance(1)
            self.container.watchdog.tick()

        for _ in range(seconds):
            self.on_loop(second)

    def decision(self):
        return self.client.get("/api/v1/junction/decision", headers=SENSOR).json()

    def rows(self, sql):
        self.client.portal.call(self.container.writer.flush)
        return [tuple(row) for row in self.container.database.query(sql)]


@pytest.fixture
def server(tmp_path):
    clock = FakeClock(START)
    settings = make_settings(database_path=str(tmp_path / "test.db"))
    with TestClient(create_app(settings, clock)) as client:
        yield Server(client, clock)


@pytest.fixture
def smart(server):
    body = {"id": "cam-1", "type": "camera", "is_critical": True}
    server.client.post("/api/v1/sensors", json=body, headers=ADMIN)
    server.run(70, "cam-1")
    assert server.decision()["mode"] == "SMART"
    return server


def test_loop_starts_with_the_server(server):
    assert server.decision()["reason"] == "NO_SENSORS"
    assert server.client.get("/health").json()["status"] == "ok"


def test_silence_alone_leads_to_fixed_time(smart):
    smart.run(4)
    assert smart.decision()["mode"] == "SMART"

    smart.run(2)

    decision = smart.decision()
    assert decision["mode"] == "FIXED_TIME"
    assert decision["reason"] == "CRITICAL_SENSOR_UNHEALTHY"
    assert decision["unhealthy_sensor_ids"] == ["cam-1"]


@pytest.mark.parametrize("jump", [3600, -3600])
def test_clock_jump_is_recorded_and_changes_nothing(smart, jump):
    before = smart.decision()["decided_at"]
    smart.on_loop(smart.clock.jump_wall, jump)
    smart.run(3, "cam-1")

    after = smart.decision()
    assert after["mode"] == "SMART"
    elapsed = datetime.fromisoformat(after["decided_at"]) - datetime.fromisoformat(
        before
    )
    assert elapsed == timedelta(seconds=3)
    assert smart.rows("SELECT jump_seconds FROM clock_anomalies") == [(jump,)]
    health = smart.client.get("/health").json()
    assert (health["status"], health["clock_anomalies"]) == ("ok", 1)


def test_stalled_loop_is_visible_and_safe(smart):
    smart.client.portal.call(smart.container.watchdog.stop)
    smart.on_loop(smart.clock.advance, 4)

    response = smart.client.get("/health")
    assert response.status_code == 503
    assert response.json()["status"] == "stalled"
    assert response.json()["seconds_since_evaluation"] == 4
    decision = smart.decision()
    assert (decision["mode"], decision["reason"]) == ("FIXED_TIME", "WATCHDOG_STALLED")


def test_storage_outage_is_visible_but_not_fatal(smart):
    smart.client.portal.call(smart.container.writer.flush)
    smart.container.database.close()
    smart.run(3, "cam-1")
    smart.client.portal.call(smart.container.writer.flush)

    response = smart.client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "degraded"
    assert response.json()["lost_writes"] == 3
    assert smart.decision()["mode"] == "SMART"


def test_public_health_reveals_no_sensors(smart):
    smart.run(10)

    assert "cam-1" not in smart.client.get("/health").text


def test_old_heartbeats_are_purged(smart):
    count = "SELECT count(*) FROM heartbeats"
    assert smart.rows(count) == [(70,)]

    smart.on_loop(smart.clock.advance, 8 * 24 * 3600)
    smart.run(1, "cam-1")

    assert smart.rows(count) == [(1,)]


def test_startup_earlier_than_stored_data_is_reported(tmp_path):
    settings = make_settings(database_path=str(tmp_path / "test.db"))
    with TestClient(create_app(settings, FakeClock(START))):
        pass

    early = FakeClock(START - timedelta(hours=1))
    with TestClient(create_app(settings, early)) as client:
        server = Server(client, early)
        assert client.get("/health").json()["clock_anomalies"] == 1
        assert server.rows("SELECT jump_seconds FROM clock_anomalies") == [(-3600,)]


def test_nothing_keeps_running_after_shutdown(tmp_path):
    async def scenario():
        settings = make_settings(database_path=str(tmp_path / "test.db"))
        container = Container(settings, FakeClock(START))
        await container.start()
        await container.stop()
        return asyncio.all_tasks() - {asyncio.current_task()}

    assert asyncio.run(scenario()) == set()


# --- The runner alone ---


class Storage(FakeStorage):
    def delete_before(self, cutoff):
        self.rows.append(cutoff)


class Junction:
    def __init__(self, failures=0):
        self.calls = 0
        self.failures = failures
        self.enough = asyncio.Event()

    def evaluate(self):
        self.calls += 1
        if self.calls >= 5:
            self.enough.set()
        if self.calls <= self.failures:
            raise RuntimeError("bug")


def make_runner(junction, clock=None, storage=None):
    storage = storage or Storage()
    return WatchdogRunner(
        TrustedClock(clock or FakeClock(START), jump_threshold_s=2),
        junction,
        Storage(),
        storage,
        HistoryWriter(),
        interval_s=0.001,
        retention=timedelta(days=7),
    )


def test_failing_evaluations_do_not_stop_the_loop(caplog):
    caplog.set_level("INFO")

    async def scenario():
        junction = Junction(failures=3)
        runner = make_runner(junction)
        runner.start()
        runner.start()  # A second start must not create a second loop.
        await asyncio.wait_for(junction.enough.wait(), timeout=5)
        await runner.stop()
        await runner.stop()
        calls = junction.calls
        await asyncio.sleep(0.01)
        assert junction.calls == calls

    asyncio.run(scenario())
    assert [r.levelname for r in caplog.records] == ["ERROR", "INFO"]


def test_junction_is_evaluated_even_if_the_clock_check_fails():
    class BrokenClock(FakeClock):
        broken = False

        def utc_now(self):
            if self.broken:
                raise OSError("no clock")
            return super().utc_now()

    async def scenario():
        clock, junction = BrokenClock(START), Junction()
        runner = make_runner(junction, clock)
        clock.broken = True
        with pytest.raises(OSError):
            runner.tick()
        assert junction.calls == 1

    asyncio.run(scenario())


def test_purge_runs_once_an_hour():
    async def scenario():
        clock, storage = FakeClock(START), Storage()
        runner = make_runner(Junction(), clock, storage)
        runner._writer.start()
        for _ in range(3):
            runner.tick()
        clock.advance(3599)
        runner.tick()
        clock.advance(1)
        runner.tick()
        await runner._writer.stop()
        week = timedelta(days=7)
        assert storage.rows == [START - week, START - week + timedelta(hours=1)]

    asyncio.run(scenario())
