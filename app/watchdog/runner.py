import asyncio
import logging
from collections.abc import Sequence
from datetime import datetime, timedelta

from app.shared.clock import ClockAnomaly, TrustedClock
from app.shared.events import EventRecorder, EventType
from app.shared.history_writer import HistoryWriter
from app.watchdog.ports import ClockAnomalyRepository, Junction, PurgeableHistory

logger = logging.getLogger(__name__)
PURGE_INTERVAL_S = 3600.0


class WatchdogRunner:
    """Evaluates the junction regularly, because silence triggers no event."""

    def __init__(
        self,
        clock: TrustedClock,
        junction: Junction,
        anomalies: ClockAnomalyRepository,
        writer: HistoryWriter,
        interval_s: float,
        retention: Sequence[tuple[PurgeableHistory, timedelta]],
        events: EventRecorder,
    ) -> None:
        self._clock = clock
        self._junction = junction
        self._anomalies = anomalies
        self._writer = writer
        self._interval_s = interval_s
        self._retention = retention
        self._events = events
        self._last_purge: float | None = None
        self._is_failing = False
        self._task: asyncio.Task[None] | None = None
        self.anomaly_count = 0

    def check_startup_clock(self, last_recorded: datetime | None) -> None:
        self._report(self._clock.check_against(last_recorded))

    def tick(self) -> None:
        # The decision comes first, so nothing below can prevent it.
        self._junction.evaluate()
        self._report(self._clock.check())
        self._purge_if_due()

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)
        self._task = None

    async def _run(self) -> None:
        while True:
            self._safe_tick()
            await asyncio.sleep(self._interval_s)

    def _safe_tick(self) -> None:
        """Keep the loop alive. Without fresh decisions the API falls back."""
        try:
            self.tick()
        except Exception:
            if not self._is_failing:
                logger.exception("Watchdog evaluation failed")
            self._is_failing = True
        else:
            if self._is_failing:
                logger.info("Watchdog evaluation works again")
            self._is_failing = False

    def _report(self, anomaly: ClockAnomaly | None) -> None:
        if anomaly is None:
            return
        self.anomaly_count += 1
        logger.warning("System clock jumped by %.1f seconds", anomaly.jump_seconds)
        self._writer.submit(self._anomalies.add, anomaly)
        self._events.record(
            EventType.CLOCK_JUMPED, jump_seconds=round(anomaly.jump_seconds, 1)
        )

    def _purge_if_due(self) -> None:
        now = self._clock.monotonic()
        if self._last_purge is not None and now - self._last_purge < PURGE_INTERVAL_S:
            return
        self._last_purge = now
        for history, kept_for in self._retention:
            cutoff = self._clock.utc_now() - kept_for
            self._writer.submit(history.delete_before, cutoff)
