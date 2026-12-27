import json
from datetime import datetime

from app.modules.junction.domain import DecisionRecord, Mode, Reason
from app.shared.database import Database, from_text, to_text


class SqliteDecisionRepository:
    def __init__(self, database: Database) -> None:
        self._database = database

    def add(self, record: DecisionRecord) -> None:
        self._database.execute(
            "INSERT INTO decisions (mode, reason, unhealthy_sensor_ids, decided_at) "
            "VALUES (?, ?, ?, ?)",
            (
                record.mode.value,
                record.reason.value,
                json.dumps(record.unhealthy_sensor_ids),
                to_text(record.decided_at),
            ),
        )

    def list_recent(self, limit: int) -> list[DecisionRecord]:
        rows = self._database.query(
            "SELECT * FROM decisions ORDER BY id DESC LIMIT ?", (limit,)
        )
        return [
            DecisionRecord(
                Mode(row["mode"]),
                Reason(row["reason"]),
                tuple(json.loads(row["unhealthy_sensor_ids"])),
                from_text(row["decided_at"]),
            )
            for row in rows
        ]

    def last_recorded_at(self) -> datetime | None:
        recent = self.list_recent(1)
        return recent[0].decided_at if recent else None
