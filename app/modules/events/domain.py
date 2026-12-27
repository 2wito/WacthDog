from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.shared.events import EventType

MAX_PAGE = 500


@dataclass(frozen=True)
class Event:
    type: EventType
    occurred_at: datetime
    sensor_id: str | None = None
    details: Mapping[str, Any] = field(default_factory=dict)
    id: int | None = None  # Given by storage. A higher id was recorded later.


@dataclass(frozen=True)
class EventFilter:
    """Empty fields match everything. `until` is exclusive."""

    since: datetime | None = None
    until: datetime | None = None
    types: tuple[EventType, ...] = ()
    sensor_id: str | None = None
    before_id: int | None = None


@dataclass(frozen=True)
class EventPage:
    """Newest first. `next_before_id` is None on the last page."""

    events: list[Event]
    next_before_id: int | None
