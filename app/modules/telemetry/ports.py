from datetime import datetime
from typing import Protocol

from app.modules.telemetry.domain import Heartbeat, Sensor
from app.shared.status import Fault, ReportedStatus


class SensorRepository(Protocol):
    def add(self, sensor: Sensor) -> None: ...

    def update(self, sensor: Sensor) -> None: ...

    def remove(self, sensor_id: str) -> None: ...

    def list_all(self) -> list[Sensor]: ...


class HeartbeatRepository(Protocol):
    def add(self, heartbeat: Heartbeat) -> None: ...

    def delete_before(self, cutoff: datetime) -> int:
        """Return how many heartbeats were deleted."""
        ...

    def last_recorded_at(self) -> datetime | None:
        """Time of the newest row, to check the clock at startup."""
        ...


class HealthTracker(Protocol):
    def track(self, sensor_id: str) -> None: ...

    def untrack(self, sensor_id: str) -> None: ...

    def record_heartbeat(
        self, sensor_id: str, status: ReportedStatus, now: float
    ) -> bool: ...


class FaultObserver(Protocol):
    def observe(self, sensor_id: str, fault: Fault | None, now: float) -> None: ...

    def forget(self, sensor_id: str) -> None: ...
