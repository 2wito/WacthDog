from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import AfterValidator, AwareDatetime, BaseModel

from app.modules.events.domain import MAX_PAGE, EventFilter
from app.modules.events.service import EventService
from app.shared.api_security import ApiKeys
from app.shared.events import EventType
from app.shared.validation import to_utc

UtcTime = Annotated[AwareDatetime, AfterValidator(to_utc)]
MAX_SQLITE_INTEGER = 2**63 - 1


class EventView(BaseModel):
    """`details` may hold text from sensors: never show it as HTML."""

    id: int
    type: EventType
    occurred_at: datetime
    sensor_id: str | None
    details: dict[str, Any]


class EventPageView(BaseModel):
    events: list[EventView]
    next_before_id: int | None


def create_router(events: EventService, keys: ApiKeys) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/events",
        tags=["events"],
        dependencies=[Depends(keys.require_any)],
    )

    @router.get("")
    async def search_events(
        since: UtcTime | None = None,
        until: UtcTime | None = None,
        type: Annotated[list[EventType] | None, Query()] = None,
        sensor_id: Annotated[str | None, Query(max_length=64)] = None,
        before_id: Annotated[int | None, Query(ge=1, le=MAX_SQLITE_INTEGER)] = None,
        limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 100,
    ) -> EventPageView:
        """Newest first. Pass `next_before_id` as `before_id` for older events."""
        wanted = EventFilter(since, until, tuple(type or ()), sensor_id, before_id)
        page = await events.search(wanted, limit)
        return EventPageView(
            events=[
                EventView(
                    id=event.id or 0,
                    type=event.type,
                    occurred_at=event.occurred_at,
                    sensor_id=event.sensor_id,
                    details=dict(event.details),
                )
                for event in page.events
            ],
            next_before_id=page.next_before_id,
        )

    @router.get("/sensor-ids")
    async def list_sensor_ids() -> list[str]:
        """Every sensor in the log, including removed ones."""
        return await events.sensor_ids()

    return router
