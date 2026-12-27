import asyncio
import threading
from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.modules.alerts.domain import AlertNotFound
from app.modules.alerts.service import AlertService
from app.modules.health.domain import HealthPolicy, SensorState
from app.modules.health.service import HealthService
from app.modules.junction.adapters.health_source import SensorHealthSource
from app.modules.junction.domain import (
    JunctionController,
    JunctionPolicy,
    Mode,
    Reason,
)
from app.modules.junction.service import JunctionService
from app.modules.telemetry.domain import (
    RateLimited,
    Sensor,
    SensorAlreadyExists,
    SensorNotFound,
)
from app.modules.telemetry.rate_limit import HeartbeatRateLimiter
from app.modules.telemetry.service import TelemetryService
from app.shared.errors import StorageUnavailable
from app.shared.history_writer import HistoryWriter
from app.shared.status import FaultCode, ReportedStatus
from tests.fakes import (
    FakeAlertRepository,
    FakeClock,
    FakeDecisionRepository,
    FakeEvents,
    FakeSensorRepository,
    FakeStorage,
)

OK = ReportedStatus.OK
FAULT = ReportedStatus.FAULT
START = datetime(2026, 1, 1, tzinfo=UTC)
CAMERA = Sensor("cam-1", "camera", is_critical=True)


class Repositories:
    def __init__(self):
        self.sensors = FakeSensorRepository()
        self.heartbeats = FakeStorage()
        self.transitions = FakeStorage()
        self.alerts = FakeAlertRepository()
        self.decisions = FakeDecisionRepository()

    def set_outage(self, fail):
        for repository in vars(self).values():
            repository.fail = fail


class System:
    """All services wired together with fakes."""

    def __init__(self, repositories):
        self.repos = repositories
        self.clock = FakeClock(START)
        self.writer = HistoryWriter()
        self.events = FakeEvents()
        self.health = HealthService(
            HealthPolicy(stale_after_s=5, flap_window_s=60, flap_transitions=4),
            self.clock,
            repositories.transitions,
            self.writer,
            self.events,
        )
        self.alerts = AlertService(
            60, self.clock, repositories.alerts, self.writer, self.events
        )
        self.telemetry = TelemetryService(
            self.clock,
            repositories.sensors,
            repositories.heartbeats,
            self.writer,
            self.health,
            self.alerts,
            HeartbeatRateLimiter(limit=3, window_s=1),
            self.events,
        )
        self.junction = JunctionService(
            JunctionController(
                JunctionPolicy(
                    emergency_unhealthy_ratio=0.5,
                    recovery_healthy_ratio=0.7,
                    recovery_hold_s=60,
                    max_evaluation_gap_s=3,
                )
            ),
            SensorHealthSource(self.telemetry, self.health),
            self.clock,
            repositories.decisions,
            self.writer,
            valid_for_s=3,
            events=self.events,
        )

    async def __aenter__(self):
        await self.telemetry.load()
        await self.alerts.load({sensor.id for sensor in self.telemetry.sensors()})
        self.writer.start()
        return self

    async def __aexit__(self, *_):
        await self.writer.stop()

    def run(self, seconds, *sensor_ids):
        """Send one heartbeat per second from each sensor and evaluate."""
        for _ in range(seconds):
            for sensor_id in sensor_ids:
                self.telemetry.ingest(sensor_id, OK)
            self.junction.evaluate()
            self.clock.advance(1)


def scenario(test):
    """Run an async test body with a fresh system."""

    def run():
        async def main():
            async with System(Repositories()) as system:
                await test(system)

        asyncio.run(main())

    run.__name__ = test.__name__
    return run


# --- Sensor registry ---


@scenario
async def test_registered_sensor_is_stored_and_unknown(system):
    await system.telemetry.register(CAMERA)

    assert system.telemetry.sensors() == [CAMERA]
    assert system.repos.sensors.rows == [CAMERA]
    assert system.health.evaluate() == {"cam-1": SensorState.UNKNOWN}


@scenario
async def test_simultaneous_registrations_create_one_sensor(system):
    results = await asyncio.gather(
        *(system.telemetry.register(CAMERA) for _ in range(5)), return_exceptions=True
    )

    assert results.count(None) == 1
    assert sum(isinstance(r, SensorAlreadyExists) for r in results) == 4
    assert system.repos.sensors.rows == [CAMERA]


@scenario
async def test_failed_registration_changes_nothing(system):
    system.repos.set_outage(True)
    with pytest.raises(StorageUnavailable):
        await system.telemetry.register(CAMERA)
    assert system.telemetry.sensors() == []

    system.repos.set_outage(False)
    await system.telemetry.register(CAMERA)


@scenario
async def test_failed_removal_keeps_the_sensor_monitored(system):
    await system.telemetry.register(CAMERA)
    system.repos.set_outage(True)

    with pytest.raises(StorageUnavailable):
        await system.telemetry.remove("cam-1")

    assert system.health.evaluate() == {"cam-1": SensorState.UNKNOWN}


@scenario
async def test_reregistered_sensor_has_no_history(system):
    await system.telemetry.register(CAMERA)
    for _ in range(3):
        system.telemetry.ingest("cam-1", FAULT)
        system.clock.advance(10)
    for _ in range(3):
        system.telemetry.ingest("cam-1", FAULT)

    await system.telemetry.remove("cam-1")
    assert system.alerts.open_alerts() == []
    assert system.health.evaluate() == {}
    await system.telemetry.register(CAMERA)

    assert system.health.evaluate() == {"cam-1": SensorState.UNKNOWN}
    system.telemetry.ingest("cam-1", OK)
    assert system.health.evaluate() == {"cam-1": SensorState.ONLINE}


@scenario
async def test_unknown_sensor_is_rejected_everywhere(system):
    with pytest.raises(SensorNotFound):
        system.telemetry.ingest("ghost", OK)
    with pytest.raises(SensorNotFound):
        await system.telemetry.remove("ghost")


def test_restart_restores_sensors_as_unknown_and_keeps_acknowledgements():
    async def main():
        repositories = Repositories()
        async with System(repositories) as before:
            await before.telemetry.register(CAMERA)
            before.telemetry.ingest("cam-1", FAULT, fault_code="NO_IMAGE")
            [alert] = before.alerts.open_alerts()
            before.alerts.acknowledge(alert.id)

        async with System(repositories) as after:
            assert after.health.evaluate() == {"cam-1": SensorState.UNKNOWN}
            after.telemetry.ingest("cam-1", FAULT, fault_code="NO_IMAGE")
            [restored] = after.alerts.open_alerts()
            assert restored.id == alert.id
            assert not restored.needs_attention

    asyncio.run(main())


@pytest.mark.parametrize(
    "sensor_id", ["", " ", "a/b", "..", "cam 1", "cam\n", "מצלמה", "x" * 65]
)
def test_sensor_id_must_be_safe_in_a_url(sensor_id):
    with pytest.raises(ValueError):
        Sensor(sensor_id, "camera")


@pytest.mark.parametrize("sensor_type", ["", "  ", "x" * 65, "a\nb", "\ud800"])
def test_sensor_type_is_required(sensor_type):
    with pytest.raises(ValueError):
        Sensor("cam-1", sensor_type)


@pytest.mark.parametrize("operation", ["register", "remove"])
def test_cancelled_request_does_not_leave_storage_and_memory_apart(operation):
    @scenario
    async def body(system):
        if operation == "remove":
            await system.telemetry.register(CAMERA)
        started, release = threading.Event(), threading.Event()
        name = "add" if operation == "register" else "remove"
        original = getattr(system.repos.sensors, name)

        def slow(argument):
            started.set()
            release.wait(5)
            original(argument)

        setattr(system.repos.sensors, name, slow)
        argument = CAMERA if operation == "register" else "cam-1"
        request = asyncio.create_task(getattr(system.telemetry, operation)(argument))
        while not started.is_set():
            await asyncio.sleep(0)
        request.cancel()
        await asyncio.gather(request, return_exceptions=True)
        release.set()

        # Waits its turn behind the cancelled request.
        await system.telemetry.register(Sensor("cam-2", "camera"))
        ids = [sensor.id for sensor in system.telemetry.sensors()]
        assert ids == [sensor.id for sensor in system.repos.sensors.rows]
        assert set(system.health.evaluate()) == set(ids)

    body()


# --- Heartbeats ---


@scenario
async def test_heartbeat_uses_server_time_not_sensor_time(system):
    await system.telemetry.register(CAMERA)
    sent_at = datetime(1999, 1, 1, 2, 0, tzinfo=timezone(timedelta(hours=2)))

    heartbeat = system.telemetry.ingest("cam-1", OK, sent_at=sent_at, metrics={"t": 40})
    await system.writer.flush()

    assert heartbeat.received_at == START
    assert heartbeat.sent_at == datetime(1999, 1, 1, tzinfo=UTC)
    assert heartbeat.sent_at.tzinfo is UTC
    assert system.health.evaluate() == {"cam-1": SensorState.ONLINE}
    assert system.repos.heartbeats.rows == [heartbeat]


@pytest.mark.parametrize(
    "bad",
    [
        {"status": "BROKEN"},
        {"sent_at": datetime(2026, 1, 1)},
        {"sent_at": datetime.min.replace(tzinfo=timezone(timedelta(hours=2)))},
        {"metrics": {"t": float("nan")}},
        {"metrics": {"t": 10**400}},
        {"metrics": {"t": "hot"}},
        {"metrics": {"t": True}},
        {"metrics": {"": 1}},
        {"metrics": {"x" * 65: 1}},
        {"metrics": {str(i): 1 for i in range(51)}},
    ],
)
def test_invalid_heartbeat_changes_nothing(bad):
    @scenario
    async def body(system):
        await system.telemetry.register(CAMERA)
        for _ in range(5):
            with pytest.raises(ValueError):
                system.telemetry.ingest("cam-1", **({"status": OK} | bad))
        assert system.health.evaluate() == {"cam-1": SensorState.UNKNOWN}
        # Rejected input does not use up the rate limit either.
        system.telemetry.ingest("cam-1", OK)

    body()


@scenario
async def test_too_many_heartbeats_are_rejected(system):
    await system.telemetry.register(CAMERA)
    for _ in range(3):
        system.telemetry.ingest("cam-1", OK)

    with pytest.raises(RateLimited) as error:
        system.telemetry.ingest("cam-1", OK)
    assert error.value.retry_after_s == 1

    system.clock.advance(1)
    system.telemetry.ingest("cam-1", OK)


# --- Alerts ---


@scenario
async def test_acknowledging_does_not_make_the_junction_safe(system):
    await system.telemetry.register(CAMERA)
    system.run(61, "cam-1")
    assert system.junction.current().mode is Mode.SMART

    system.telemetry.ingest("cam-1", FAULT, "NO_IMAGE", "black frame")
    [alert] = system.alerts.open_alerts()
    assert alert.fault.code is FaultCode.NO_IMAGE
    system.alerts.acknowledge(alert.id)
    system.junction.evaluate()

    assert system.health.evaluate() == {"cam-1": SensorState.FAULTY}
    assert system.junction.current().reason is Reason.CRITICAL_SENSOR_UNHEALTHY


@scenario
async def test_ok_with_fault_code_makes_the_sensor_faulty(system):
    await system.telemetry.register(CAMERA)
    system.telemetry.ingest("cam-1", OK, "OVERHEATING")

    assert system.health.evaluate() == {"cam-1": SensorState.FAULTY}


@scenario
async def test_acknowledging_an_alert_that_just_resolved_is_harmless(system):
    await system.telemetry.register(CAMERA)
    system.telemetry.ingest("cam-1", FAULT)
    [alert] = system.alerts.open_alerts()
    system.run(62, "cam-1")
    assert system.alerts.open_alerts() == []

    result = system.alerts.acknowledge(alert.id)

    assert result.resolved_at is not None
    with pytest.raises(AlertNotFound):
        system.alerts.acknowledge("missing")


def test_alert_of_a_removed_sensor_is_closed_at_startup():
    async def main():
        repositories = Repositories()
        async with System(repositories) as before:
            await before.telemetry.register(CAMERA)
            before.telemetry.ingest("cam-1", FAULT)
        # The sensor was removed, but the write that closed its alert was lost.
        repositories.sensors.rows.clear()

        async with System(repositories) as after:
            assert after.alerts.open_alerts() == []
        assert repositories.alerts.list_open() == []

    asyncio.run(main())


# --- Junction ---


@scenario
async def test_silence_leads_to_fixed_time(system):
    await system.telemetry.register(CAMERA)
    system.run(61, "cam-1")
    assert system.junction.current().mode is Mode.SMART

    system.run(10)

    current = system.junction.current()
    assert current.mode is Mode.FIXED_TIME
    assert current.unhealthy_sensor_ids == ("cam-1",)


@scenario
async def test_decision_before_the_first_evaluation_is_safe(system):
    assert system.junction.current().mode is Mode.FIXED_TIME
    assert system.junction.current().reason is Reason.STARTUP


@scenario
async def test_old_decision_expires(system):
    await system.telemetry.register(CAMERA)
    system.run(61, "cam-1")

    system.clock.advance(1)  # Two seconds since the last evaluation.
    current = system.junction.current()
    assert (current.mode, current.valid_for_s) == (Mode.SMART, 1)

    system.clock.advance(1)
    current = system.junction.current()
    assert current.mode is Mode.FIXED_TIME
    assert current.reason is Reason.WATCHDOG_STALLED


@scenario
async def test_only_mode_changes_are_recorded(system):
    await system.telemetry.register(CAMERA)
    system.run(100, "cam-1")
    system.run(20)
    await system.writer.flush()

    history = await system.junction.history(limit=10)

    assert [record.mode for record in history] == [
        Mode.FIXED_TIME,
        Mode.SMART,
        Mode.FIXED_TIME,
    ]
    assert history[0].decided_at > history[1].decided_at
    states = [change.state for change in system.repos.transitions.rows]
    assert states == [SensorState.ONLINE, SensorState.STALE]


@pytest.mark.parametrize("limit", [0, -1, 1001, 2**70])
def test_history_limit_is_bounded(limit):
    @scenario
    async def body(system):
        with pytest.raises(ValueError):
            await system.junction.history(limit)

    body()


# --- Storage outage ---


@scenario
async def test_storage_outage_does_not_stop_decisions(system):
    await system.telemetry.register(CAMERA)
    system.repos.set_outage(True)

    system.run(61, "cam-1")
    await system.writer.flush()
    assert system.junction.current().mode is Mode.SMART
    assert not system.writer.is_healthy

    system.telemetry.ingest("cam-1", FAULT)
    [alert] = system.alerts.open_alerts()
    system.alerts.acknowledge(alert.id)
    system.junction.evaluate()
    await system.writer.flush()

    assert system.junction.current().mode is Mode.FIXED_TIME
    assert not system.alerts.open_alerts()[0].needs_attention
