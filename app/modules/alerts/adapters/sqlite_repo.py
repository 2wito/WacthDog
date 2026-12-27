from app.modules.alerts.domain import Alert
from app.shared.database import (
    Database,
    from_optional_text,
    from_text,
    to_optional_text,
    to_text,
)
from app.shared.status import Fault, FaultCode


class SqliteAlertRepository:
    def __init__(self, database: Database) -> None:
        self._database = database

    def save(self, alert: Alert) -> None:
        self._database.execute(
            "INSERT INTO alerts (id, sensor_id, fault_code, fault_message, "
            "raised_at, acknowledged_at, resolved_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (id) DO UPDATE SET "
            "acknowledged_at = excluded.acknowledged_at, "
            "resolved_at = excluded.resolved_at",
            (
                alert.id,
                alert.sensor_id,
                alert.fault.code.value,
                alert.fault.message,
                to_text(alert.raised_at),
                to_optional_text(alert.acknowledged_at),
                to_optional_text(alert.resolved_at),
            ),
        )

    def list_open(self) -> list[Alert]:
        """Oldest first."""
        rows = self._database.query(
            "SELECT * FROM alerts WHERE resolved_at IS NULL ORDER BY raised_at, rowid"
        )
        return [
            Alert(
                id=row["id"],
                sensor_id=row["sensor_id"],
                fault=Fault(FaultCode(row["fault_code"]), row["fault_message"]),
                raised_at=from_text(row["raised_at"]),
                acknowledged_at=from_optional_text(row["acknowledged_at"]),
            )
            for row in rows
        ]
