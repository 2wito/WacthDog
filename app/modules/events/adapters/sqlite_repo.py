import json
from datetime import datetime
from typing import Any

from app.modules.events.domain import Event, EventFilter
from app.shared.database import Database, from_text, to_text
from app.shared.events import EventType


class SqliteEventRepository:
    def __init__(self, database: Database) -> None:
        self._database = database

    def add(self, event: Event) -> None:
        self._database.execute(
            "INSERT INTO events (type, occurred_at, sensor_id, details) "
            "VALUES (?, ?, ?, ?)",
            (
                event.type.value,
                to_text(event.occurred_at),
                event.sensor_id,
                json.dumps(event.details, allow_nan=False),
            ),
        )

    def search(self, wanted: EventFilter, limit: int) -> list[Event]:
        # Only the constant texts below enter the SQL. Values are parameters.
        conditions = ["1 = 1"]
        parameters: list[Any] = []
        if wanted.since is not None:
            conditions.append("occurred_at >= ?")
            parameters.append(to_text(wanted.since))
        if wanted.until is not None:
            conditions.append("occurred_at < ?")
            parameters.append(to_text(wanted.until))
        if wanted.types:
            marks = ", ".join("?" * len(wanted.types))
            conditions.append(f"type IN ({marks})")
            parameters.extend(wanted.types)
        if wanted.sensor_id is not None:
            conditions.append("sensor_id = ?")
            parameters.append(wanted.sensor_id)
        if wanted.before_id is not None:
            conditions.append("id < ?")
            parameters.append(wanted.before_id)
        rows = self._database.query(
            "SELECT * FROM events WHERE "  # nosec B608: constant texts only
            + " AND ".join(conditions)
            + " ORDER BY id DESC LIMIT ?",
            (*parameters, limit),
        )
        return [
            Event(
                type=EventType(row["type"]),
                occurred_at=from_text(row["occurred_at"]),
                sensor_id=row["sensor_id"],
                details=json.loads(row["details"]),
                id=row["id"],
            )
            for row in rows
        ]

    def sensor_ids(self) -> list[str]:
        rows = self._database.query(
            "SELECT DISTINCT sensor_id FROM events "
            "WHERE sensor_id IS NOT NULL ORDER BY sensor_id"
        )
        return [row["sensor_id"] for row in rows]

    def delete_before(self, cutoff: datetime) -> int:
        return self._database.execute(
            "DELETE FROM events WHERE occurred_at < ?", (to_text(cutoff),)
        )
