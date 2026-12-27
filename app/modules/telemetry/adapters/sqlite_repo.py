import json
import sqlite3
from datetime import datetime

from app.modules.telemetry.domain import Heartbeat, Sensor, SensorAlreadyExists
from app.shared.database import Database, from_text, to_optional_text, to_text


class SqliteSensorRepository:
    def __init__(self, database: Database) -> None:
        self._database = database

    def add(self, sensor: Sensor) -> None:
        try:
            self._database.execute(
                "INSERT INTO sensors (id, type, is_critical, name) VALUES (?, ?, ?, ?)",
                (sensor.id, sensor.type, int(sensor.is_critical), sensor.name),
            )
        except sqlite3.IntegrityError as error:
            raise SensorAlreadyExists(sensor.id) from error

    def update(self, sensor: Sensor) -> None:
        self._database.execute(
            "UPDATE sensors SET type = ?, is_critical = ?, name = ? WHERE id = ?",
            (sensor.type, int(sensor.is_critical), sensor.name, sensor.id),
        )

    def remove(self, sensor_id: str) -> None:
        self._database.execute("DELETE FROM sensors WHERE id = ?", (sensor_id,))

    def list_all(self) -> list[Sensor]:
        rows = self._database.query("SELECT * FROM sensors ORDER BY rowid")
        return [
            Sensor(row["id"], row["type"], bool(row["is_critical"]), row["name"])
            for row in rows
        ]


class SqliteHeartbeatRepository:
    def __init__(self, database: Database) -> None:
        self._database = database

    def add(self, heartbeat: Heartbeat) -> None:
        fault = heartbeat.fault
        self._database.execute(
            "INSERT INTO heartbeats (sensor_id, received_at, fault_code, "
            "fault_message, sent_at, metrics) VALUES (?, ?, ?, ?, ?, ?)",
            (
                heartbeat.sensor_id,
                to_text(heartbeat.received_at),
                fault.code.value if fault else None,
                fault.message if fault else None,
                to_optional_text(heartbeat.sent_at),
                json.dumps(heartbeat.metrics, allow_nan=False),
            ),
        )

    def delete_before(self, cutoff: datetime) -> int:
        return self._database.execute(
            "DELETE FROM heartbeats WHERE received_at < ?", (to_text(cutoff),)
        )

    def last_recorded_at(self) -> datetime | None:
        rows = self._database.query(
            "SELECT received_at FROM heartbeats ORDER BY id DESC LIMIT 1"
        )
        return from_text(rows[0]["received_at"]) if rows else None
