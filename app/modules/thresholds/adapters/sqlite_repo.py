import json
from typing import Any

from app.shared.database import Database


class SqliteThresholdRepository:
    def __init__(self, database: Database) -> None:
        self._database = database

    def load(self) -> dict[str, Any]:
        rows = self._database.query("SELECT overrides FROM thresholds")
        return dict(json.loads(rows[0]["overrides"])) if rows else {}

    def save(self, overrides: dict[str, Any]) -> None:
        self._database.execute(
            "INSERT INTO thresholds (id, overrides) VALUES (1, ?) "
            "ON CONFLICT (id) DO UPDATE SET overrides = excluded.overrides",
            (json.dumps(overrides, allow_nan=False),),
        )
