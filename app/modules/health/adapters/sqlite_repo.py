from app.modules.health.domain import StateChange
from app.shared.database import Database, to_text


class SqliteTransitionRepository:
    def __init__(self, database: Database) -> None:
        self._database = database

    def add(self, change: StateChange) -> None:
        self._database.execute(
            "INSERT INTO sensor_transitions (sensor_id, previous, state, changed_at) "
            "VALUES (?, ?, ?, ?)",
            (
                change.sensor_id,
                change.previous.value,
                change.state.value,
                to_text(change.changed_at),
            ),
        )
