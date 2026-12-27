from typing import Protocol

from app.modules.junction.domain import DecisionRecord, SensorView


class SensorViewSource(Protocol):
    def current_views(self) -> list[SensorView]: ...


class DecisionRepository(Protocol):
    def add(self, record: DecisionRecord) -> None: ...

    def list_recent(self, limit: int) -> list[DecisionRecord]:
        """Newest first."""
        ...
