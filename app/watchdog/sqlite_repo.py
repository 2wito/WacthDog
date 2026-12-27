from app.shared.clock import ClockAnomaly
from app.shared.database import Database, to_text


class SqliteClockAnomalyRepository:
    def __init__(self, database: Database) -> None:
        self._database = database

    def add(self, anomaly: ClockAnomaly) -> None:
        self._database.execute(
            "INSERT INTO clock_anomalies (detected_at, jump_seconds) VALUES (?, ?)",
            (to_text(anomaly.detected_at), anomaly.jump_seconds),
        )
