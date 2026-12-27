import asyncio
from typing import Any

from app.modules.events.domain import MAX_PAGE, Event, EventFilter, EventPage
from app.modules.events.ports import EventRepository
from app.shared.clock import Clock
from app.shared.events import EventType
from app.shared.history_writer import HistoryWriter


class EventService:
    """The log of what happened, written in the background."""

    def __init__(
        self, clock: Clock, repository: EventRepository, writer: HistoryWriter
    ) -> None:
        self._clock = clock
        self._repository = repository
        self._writer = writer

    def record(
        self, type: EventType, sensor_id: str | None = None, /, **details: Any
    ) -> None:
        event = Event(type, self._clock.utc_now(), sensor_id, details)
        self._writer.submit(self._repository.add, event)

    async def search(self, wanted: EventFilter, limit: int) -> EventPage:
        if not 1 <= limit <= MAX_PAGE:
            raise ValueError(f"limit must be between 1 and {MAX_PAGE}")
        # One extra row tells whether there is another page.
        found = await asyncio.to_thread(self._repository.search, wanted, limit + 1)
        page = found[:limit]
        has_more = len(found) > limit
        return EventPage(page, page[-1].id if has_more else None)

    async def sensor_ids(self) -> list[str]:
        return await asyncio.to_thread(self._repository.sensor_ids)
