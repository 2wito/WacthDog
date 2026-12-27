from typing import Protocol

from app.modules.events.domain import Event, EventFilter


class EventRepository(Protocol):
    def add(self, event: Event) -> None: ...

    def search(self, wanted: EventFilter, limit: int) -> list[Event]:
        """Newest first."""
        ...

    def sensor_ids(self) -> list[str]:
        """Every sensor in the log, including removed ones."""
        ...
