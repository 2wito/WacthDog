from typing import Protocol

from app.shared.clock import ClockAnomaly


class ClockAnomalyRepository(Protocol):
    def add(self, anomaly: ClockAnomaly) -> None: ...
