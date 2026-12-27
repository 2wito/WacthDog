from datetime import datetime
from typing import Protocol

from app.shared.clock import ClockAnomaly


class ClockAnomalyRepository(Protocol):
    def add(self, anomaly: ClockAnomaly) -> None: ...


class HeartbeatHistory(Protocol):
    def delete_before(self, cutoff: datetime) -> int: ...


class Junction(Protocol):
    def evaluate(self) -> object: ...
