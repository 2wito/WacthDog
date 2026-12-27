import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.modules.alerts.adapters.sqlite_repo import SqliteAlertRepository
from app.modules.alerts.domain import Alert
from app.modules.health.adapters.sqlite_repo import SqliteTransitionRepository
from app.modules.health.domain import SensorState, StateChange
from app.modules.junction.adapters.sqlite_repo import SqliteDecisionRepository
from app.modules.junction.domain import DecisionRecord, Mode, Reason
from app.modules.telemetry.adapters.sqlite_repo import (
    SqliteHeartbeatRepository,
    SqliteSensorRepository,
)
from app.modules.telemetry.domain import Heartbeat, Sensor, SensorAlreadyExists
from app.shared.clock import ClockAnomaly
from app.shared.database import Database
from app.shared.errors import StorageUnavailable
from app.shared.status import Fault, FaultCode
from app.watchdog.sqlite_repo import SqliteClockAnomalyRepository

NOW = datetime(2026, 1, 1, 12, 0, 0, 123456, tzinfo=UTC)
CAMERA = Sensor("cam-1", "camera", is_critical=True)
RADAR = Sensor("radar-1", "radar")
ALERT = Alert("a1", "cam-1", Fault(FaultCode.NO_IMAGE, "מסך שחור"), raised_at=NOW)


@pytest.fixture
def path(tmp_path):
    return tmp_path / "test.db"


@pytest.fixture
def db(path):
    database = Database(path)
    yield database
    database.close()


def decision(mode, seconds=0, unhealthy=()):
    at = NOW + timedelta(seconds=seconds)
    return DecisionRecord(mode, Reason.HEALTHY, unhealthy, at)


def test_everything_survives_a_restart(path):
    before = Database(path)
    SqliteSensorRepository(before).add(CAMERA)
    SqliteSensorRepository(before).add(RADAR)
    acknowledged = replace(ALERT, acknowledged_at=NOW + timedelta(seconds=5))
    SqliteAlertRepository(before).save(ALERT)
    SqliteAlertRepository(before).save(acknowledged)
    record = decision(Mode.SMART, unhealthy=("cam-1", "radar-1"))
    SqliteDecisionRepository(before).add(record)
    before.close()

    after = Database(path)
    assert SqliteSensorRepository(after).list_all() == [CAMERA, RADAR]
    assert SqliteAlertRepository(after).list_open() == [acknowledged]
    assert SqliteDecisionRepository(after).list_recent(10) == [record]
    after.close()


def test_duplicate_sensor_is_rejected(db):
    repository = SqliteSensorRepository(db)
    repository.add(CAMERA)

    with pytest.raises(SensorAlreadyExists):
        repository.add(replace(CAMERA, type="other"))

    assert repository.list_all() == [CAMERA]


def test_removing_a_sensor_keeps_its_history(db):
    sensors = SqliteSensorRepository(db)
    sensors.add(CAMERA)
    SqliteHeartbeatRepository(db).add(Heartbeat("cam-1", NOW))

    sensors.remove("cam-1")

    assert sensors.list_all() == []
    assert db.query("SELECT count(*) AS n FROM heartbeats")[0]["n"] == 1


def test_heartbeat_details_are_stored(db):
    SqliteHeartbeatRepository(db).add(
        Heartbeat(
            "cam-1",
            NOW,
            fault=ALERT.fault,
            sent_at=NOW - timedelta(seconds=1),
            metrics={"temperature": 40.5},
        )
    )

    [row] = db.query("SELECT * FROM heartbeats")
    assert row["received_at"] == "2026-01-01T12:00:00.123456+00:00"
    assert row["sent_at"] == "2026-01-01T11:59:59.123456+00:00"
    assert (row["fault_code"], row["fault_message"]) == ("NO_IMAGE", "מסך שחור")
    assert row["metrics"] == '{"temperature": 40.5}'


def test_only_older_heartbeats_are_deleted(db):
    repository = SqliteHeartbeatRepository(db)
    # A whole second must sort correctly against one with microseconds.
    cutoff = NOW.replace(microsecond=0)
    for offset_us in (-1, 0, 1):
        repository.add(Heartbeat("cam-1", cutoff + timedelta(microseconds=offset_us)))

    assert repository.delete_before(cutoff) == 1
    assert db.query("SELECT count(*) AS n FROM heartbeats")[0]["n"] == 2


def test_resolved_alerts_are_not_open(db):
    repository = SqliteAlertRepository(db)
    repository.save(ALERT)
    repository.save(replace(ALERT, resolved_at=NOW))

    assert repository.list_open() == []


def test_decisions_are_listed_newest_first(db):
    repository = SqliteDecisionRepository(db)
    records = [decision(Mode.FIXED_TIME, i) for i in range(5)]
    for record in records:
        repository.add(record)

    assert repository.list_recent(2) == [records[4], records[3]]


def test_transitions_are_stored(db):
    change = StateChange("cam-1", SensorState.ONLINE, SensorState.STALE, NOW)
    SqliteTransitionRepository(db).add(change)

    [row] = db.query("SELECT * FROM sensor_transitions")
    assert (row["previous"], row["state"]) == ("ONLINE", "STALE")


def test_last_recorded_time_is_the_newest_row_not_the_latest_date(db):
    heartbeats = SqliteHeartbeatRepository(db)
    decisions = SqliteDecisionRepository(db)
    assert heartbeats.last_recorded_at() is None
    assert decisions.last_recorded_at() is None

    # One wrong date in the future must not affect every later startup.
    for days in (365, 0):
        heartbeats.add(Heartbeat("cam-1", NOW + timedelta(days=days)))
        decisions.add(decision(Mode.SMART, days * 86400))

    assert heartbeats.last_recorded_at() == NOW
    assert decisions.last_recorded_at() == NOW


def test_clock_anomalies_are_stored(db):
    SqliteClockAnomalyRepository(db).add(ClockAnomaly(NOW, -3600.0))

    [row] = db.query("SELECT * FROM clock_anomalies")
    assert row["jump_seconds"] == -3600.0


def test_hostile_text_is_stored_as_text(db):
    text = "x'); DROP TABLE sensors;--"
    SqliteSensorRepository(db).add(Sensor("cam-1", text))

    assert SqliteSensorRepository(db).list_all()[0].type == text


def test_parallel_writes_from_threads_are_all_stored(db):
    repository = SqliteHeartbeatRepository(db)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(repository.add, [Heartbeat("cam-1", NOW)] * 400))

    assert db.query("SELECT count(*) AS n FROM heartbeats")[0]["n"] == 400


# --- Failures ---


def test_closed_database_is_unavailable(db):
    db.close()
    db.close()

    with pytest.raises(StorageUnavailable):
        SqliteSensorRepository(db).list_all()
    with pytest.raises(StorageUnavailable):
        SqliteSensorRepository(db).add(CAMERA)


def test_locked_database_is_unavailable_and_then_recovers(path):
    db = Database(path, busy_timeout_s=0.05)
    other = sqlite3.connect(path, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    with pytest.raises(StorageUnavailable):
        SqliteSensorRepository(db).add(CAMERA)

    other.execute("ROLLBACK")
    other.close()
    SqliteSensorRepository(db).add(CAMERA)
    db.close()


def test_corrupt_file_is_unavailable(path):
    path.write_bytes(b"this is not a database" * 100)

    with pytest.raises(StorageUnavailable):
        Database(path)
    path.unlink()  # Fails on Windows if the connection was left open.


def test_missing_folder_is_unavailable(tmp_path):
    with pytest.raises(StorageUnavailable):
        Database(tmp_path / "missing" / "test.db")


def test_database_from_a_newer_version_is_not_touched(path):
    other = sqlite3.connect(path)
    other.execute("PRAGMA user_version = 99")
    other.close()

    with pytest.raises(StorageUnavailable, match="newer"):
        Database(path)
