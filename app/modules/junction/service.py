import asyncio
import logging

from app.modules.junction.domain import (
    CurrentDecision,
    Decision,
    DecisionRecord,
    JunctionController,
    JunctionPolicy,
    Mode,
    Reason,
)
from app.modules.junction.ports import DecisionRepository, SensorViewSource
from app.shared.clock import Clock
from app.shared.events import EventRecorder, EventType
from app.shared.history_writer import HistoryWriter

logger = logging.getLogger(__name__)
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
        events: EventRecorder,
    ) -> None:
        self._controller = controller
        self._source = source
        self._clock = clock
        self._repository = repository
        self._writer = writer
        self._valid_for_s = valid_for_s
        self._events = events
        self._latest: DecisionRecord | None = None
        self._evaluated_at = 0.0

    def use_policy(self, policy: JunctionPolicy) -> None:
        self._controller.use_policy(policy)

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
            logger.warning("Junction mode: %s (%s)", record.mode, record.reason)
            self._writer.submit(self._repository.add, record)
            self._events.record(
                EventType.MODE_CHANGED,
                mode=record.mode,
                reason=record.reason,
                unhealthy_sensor_ids=record.unhealthy_sensor_ids,
            )
        self._latest = record
        self._evaluated_at = now
        return decision

    @property
    def seconds_since_evaluation(self) -> float | None:
        if self._latest is None:
            return None
        return self._clock.monotonic() - self._evaluated_at

    @property
    def is_stalled(self) -> bool:
        age = self.seconds_since_evaluation
        return age is None or age >= self._valid_for_s

    def current(self) -> CurrentDecision:
        """The latest decision, or FIXED_TIME if it is missing or too old."""
        age = self.seconds_since_evaluation
        if self._latest is None or age is None:
            return self._safe_decision(Reason.STARTUP)
        remaining = self._valid_for_s - age
        if remaining <= 0:
            return self._safe_decision(Reason.WATCHDOG_STALLED)
        return CurrentDecision(
            self._latest.mode,
            self._latest.reason,
            self._latest.unhealthy_sensor_ids,
            self._latest.decided_at,
            valid_for_s=remaining,
            smart_in_s=self._controller.smart_in_s(self._clock.monotonic()),
        )

    async def history(self, limit: int) -> list[DecisionRecord]:
        if not 1 <= limit <= MAX_HISTORY:
            raise ValueError(f"limit must be between 1 and {MAX_HISTORY}")
        return await asyncio.to_thread(self._repository.list_recent, limit)

    def _safe_decision(self, reason: Reason) -> CurrentDecision:
        return CurrentDecision(
            Mode.FIXED_TIME, reason, (), self._clock.utc_now(), self._valid_for_s
        )
