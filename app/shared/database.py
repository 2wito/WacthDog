import sqlite3
import threading
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.shared.errors import StorageUnavailable

INITIAL_SCHEMA = """
CREATE TABLE IF NOT EXISTS sensors (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    is_critical INTEGER NOT NULL
) STRICT;

-- History tables have no foreign key: history outlives a removed sensor.
CREATE TABLE IF NOT EXISTS heartbeats (
    id INTEGER PRIMARY KEY,
    sensor_id TEXT NOT NULL,
    received_at TEXT NOT NULL,
    fault_code TEXT,
    fault_message TEXT,
    sent_at TEXT,
    metrics TEXT NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS heartbeats_received_at ON heartbeats (received_at);

CREATE TABLE IF NOT EXISTS sensor_transitions (
    id INTEGER PRIMARY KEY,
    sensor_id TEXT NOT NULL,
    previous TEXT NOT NULL,
    state TEXT NOT NULL,
    changed_at TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS alerts (
    id TEXT PRIMARY KEY,
    sensor_id TEXT NOT NULL,
    fault_code TEXT NOT NULL,
    fault_message TEXT NOT NULL,
    raised_at TEXT NOT NULL,
    acknowledged_at TEXT,
    resolved_at TEXT
) STRICT;

CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY,
    mode TEXT NOT NULL,
    reason TEXT NOT NULL,
    unhealthy_sensor_ids TEXT NOT NULL,
    decided_at TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS clock_anomalies (
    id INTEGER PRIMARY KEY,
    detected_at TEXT NOT NULL,
    jump_seconds REAL NOT NULL
) STRICT;
"""
# Sensor names, the event log (filled from existing history) and user settings.
EVENTS_AND_SETTINGS = """
ALTER TABLE sensors ADD COLUMN name TEXT NOT NULL DEFAULT '';

CREATE TABLE events (
    id INTEGER PRIMARY KEY,
    type TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    sensor_id TEXT,
    details TEXT NOT NULL
) STRICT;
CREATE INDEX events_occurred_at ON events (occurred_at);
CREATE INDEX events_sensor_id ON events (sensor_id, id);

INSERT INTO events (type, occurred_at, sensor_id, details)
SELECT 'SENSOR_STATE_CHANGED' AS type, changed_at AS occurred_at, sensor_id,
    json_object('previous', previous, 'state', state) AS details
FROM sensor_transitions
UNION ALL
SELECT 'ALERT_RAISED', raised_at, sensor_id,
    json_object('fault_code', fault_code, 'fault_message', fault_message)
FROM alerts
UNION ALL
SELECT 'ALERT_ACKNOWLEDGED', acknowledged_at, sensor_id,
    json_object('fault_code', fault_code, 'fault_message', fault_message)
FROM alerts WHERE acknowledged_at IS NOT NULL
UNION ALL
SELECT 'ALERT_RESOLVED', resolved_at, sensor_id,
    json_object('fault_code', fault_code, 'fault_message', fault_message)
FROM alerts WHERE resolved_at IS NOT NULL
UNION ALL
SELECT 'MODE_CHANGED', decided_at, NULL,
    json_object('mode', mode, 'reason', reason,
        'unhealthy_sensor_ids', json(unhealthy_sensor_ids))
FROM decisions
UNION ALL
SELECT 'CLOCK_JUMPED', detected_at, NULL, json_object('jump_seconds', jump_seconds)
FROM clock_anomalies
ORDER BY occurred_at;

CREATE TABLE thresholds (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    overrides TEXT NOT NULL
) STRICT;
"""
# The database version is the number of migrations it has. Only append.
MIGRATIONS = (INITIAL_SCHEMA, EVENTS_AND_SETTINGS)


class Database:
    """One SQLite connection shared by all threads.

    Every failure becomes StorageUnavailable, except IntegrityError, which
    means the data was refused rather than that storage is broken.
    """

    def __init__(self, path: str | Path, busy_timeout_s: float = 5.0) -> None:
        self._lock = threading.Lock()
        try:
            self._connection = sqlite3.connect(
                path, timeout=busy_timeout_s, check_same_thread=False
            )
        except sqlite3.Error as error:
            raise StorageUnavailable(str(error)) from error
        try:
            self._prepare()
        except sqlite3.Error as error:
            self.close()
            raise StorageUnavailable(str(error)) from error
        except StorageUnavailable:
            self.close()
            raise

    def execute(self, sql: str, parameters: tuple[Any, ...] = ()) -> int:
        """Run one statement in its own transaction and return affected rows."""
        with self._lock:
            try:
                with self._connection:
                    return self._connection.execute(sql, parameters).rowcount
            except sqlite3.IntegrityError:
                raise
            except sqlite3.Error as error:
                raise StorageUnavailable(str(error)) from error

    def query(self, sql: str, parameters: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            try:
                return self._connection.execute(sql, parameters).fetchall()
            except sqlite3.Error as error:
                raise StorageUnavailable(str(error)) from error

    def close(self) -> None:
        with self._lock, suppress(sqlite3.Error):
            self._connection.close()

    def _prepare(self) -> None:
        connection = self._connection
        connection.row_factory = sqlite3.Row
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise StorageUnavailable("the database was created by a newer version")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")
        for number, migration in enumerate(MIGRATIONS[version:], start=version + 1):
            # One transaction, so a crash cannot leave a half-changed database.
            connection.executescript(
                f"BEGIN IMMEDIATE; {migration} PRAGMA user_version = {number}; COMMIT;"
            )


def to_text(time: datetime) -> str:
    """Fixed-width UTC, so that text order equals time order."""
    return time.astimezone(UTC).isoformat(timespec="microseconds")


def to_optional_text(time: datetime | None) -> str | None:
    return None if time is None else to_text(time)


def from_text(text: str) -> datetime:
    return datetime.fromisoformat(text)


def from_optional_text(text: str | None) -> datetime | None:
    return None if text is None else from_text(text)
