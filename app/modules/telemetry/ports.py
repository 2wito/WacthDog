from typing import Protocol

from app.modules.telemetry.domain import Heartbeat, Sensor
from app.shared.status import Fault, ReportedStatus


class SensorRepository(Protocol):
    def add(self, sensor: Sensor) -> None: ...

    def remove(self, sensor_id: str) -> None: ...

    def list_all(self) -> list[Sensor]: ...


class HeartbeatRepository(Protocol):
    def add(self, heartbeat: Heartbeat) -> None: ...


class HealthTracker(Protocol):
    def track(self, sensor_id: str) -> None: ...

    def untrack(self, sensor_id: str) -> None: ...

    def record_heartbeat(
        self, sensor_id: str, status: ReportedStatus, now: float
    ) -> bool: ...


class FaultObserver(Protocol):
    def observe(self, sensor_id: str, fault: Fault | None, now: float) -> None: ...

    def forget(self, sensor_id: str) -> None: ...
