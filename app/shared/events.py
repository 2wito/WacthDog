from enum import StrEnum
from typing import Any, Protocol


class EventType(StrEnum):
    SENSOR_REGISTERED = "SENSOR_REGISTERED"
    SENSOR_UPDATED = "SENSOR_UPDATED"
    SENSOR_REMOVED = "SENSOR_REMOVED"
    SENSOR_STATE_CHANGED = "SENSOR_STATE_CHANGED"
    ALERT_RAISED = "ALERT_RAISED"
    ALERT_ACKNOWLEDGED = "ALERT_ACKNOWLEDGED"
    ALERT_RESOLVED = "ALERT_RESOLVED"
    MODE_CHANGED = "MODE_CHANGED"
    SETTINGS_CHANGED = "SETTINGS_CHANGED"
    CLOCK_JUMPED = "CLOCK_JUMPED"
    SERVER_STARTED = "SERVER_STARTED"


class EventRecorder(Protocol):
    def record(
        self, type: EventType, sensor_id: str | None = None, /, **details: Any
    ) -> None:
        """Never blocks and never raises. Details must be valid JSON."""
        ...
