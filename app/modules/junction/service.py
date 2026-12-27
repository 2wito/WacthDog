import asyncio

from app.modules.junction.domain import (
    CurrentDecision,
    Decision,
    DecisionRecord,
    JunctionController,
    Mode,
    Reason,
)
from app.modules.junction.ports import DecisionRepository, SensorViewSource
from app.shared.clock import Clock
from app.shared.history_writer import HistoryWriter

MAX_HISTORY = 1000


class JunctionService:
    def __init__(
        self,
        controller: JunctionController,
        source: SensorViewSource,
        clock: Clock,
        repository: DecisionRepository,
        writer: HistoryWriter,
        valid_for_s: float,
    ) -> None:
        self._controller = controller
        self._source = source
        self._clock = clock
        self._repository = repository
        self._writer = writer
        self._valid_for_s = valid_for_s
        self._latest: DecisionRecord | None = None
        self._evaluated_at = 0.0

    def evaluate(self) -> Decision:
        """Called by the watchdog loop. Only mode changes enter the history."""
        now = self._clock.monotonic()
        decision = self._controller.evaluate(self._source.current_views(), now)
        record = DecisionRecord(
            decision.mode,
            decision.reason,
            decision.unhealthy_sensor_ids,
            self._clock.utc_now(),
        )
        if self._latest is None or self._latest.mode is not record.mode:
            self._writer.submit(self._repository.add, record)
        self._latest = record
        self._evaluated_at = now
        return decision

    def current(self) -> CurrentDecision:
        """The latest decision, or FIXED_TIME if it is missing or too old."""
        if self._latest is None:
            return self._safe_decision(Reason.STARTUP)
        age = self._clock.monotonic() - self._evaluated_at
        remaining = self._valid_for_s - age
        if remaining <= 0:
            return self._safe_decision(Reason.WATCHDOG_STALLED)
        return CurrentDecision(
            self._latest.mode,
            self._latest.reason,
            self._latest.unhealthy_sensor_ids,
            self._latest.decided_at,
            valid_for_s=remaining,
        )

    async def history(self, limit: int) -> list[DecisionRecord]:
        if not 1 <= limit <= MAX_HISTORY:
            raise ValueError(f"limit must be between 1 and {MAX_HISTORY}")
        return await asyncio.to_thread(self._repository.list_recent, limit)

    def _safe_decision(self, reason: Reason) -> CurrentDecision:
        return CurrentDecision(
            Mode.FIXED_TIME, reason, (), self._clock.utc_now(), self._valid_for_s
        )
