from datetime import datetime
from typing import Protocol

from app.modules.junction.domain import DecisionRecord, SensorView


class SensorViewSource(Protocol):
    def current_views(self) -> list[SensorView]: ...


class DecisionRepository(Protocol):
    def add(self, record: DecisionRecord) -> None: ...

    def list_recent(self, limit: int) -> list[DecisionRecord]:
        """Newest first."""
        ...

    def last_recorded_at(self) -> datetime | None:
        """Time of the newest row, to check the clock at startup."""
        ...
