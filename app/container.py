import asyncio
from collections.abc import Callable
from dataclasses import fields
from datetime import datetime, timedelta

from app.config import Settings
from app.modules.alerts.adapters.sqlite_repo import SqliteAlertRepository
from app.modules.alerts.service import AlertService
from app.modules.events.adapters.sqlite_repo import SqliteEventRepository
from app.modules.events.service import EventService
from app.modules.health.adapters.sqlite_repo import SqliteTransitionRepository
from app.modules.health.domain import HealthPolicy
from app.modules.health.service import HealthService
from app.modules.junction.adapters.health_source import SensorHealthSource
from app.modules.junction.adapters.sqlite_repo import SqliteDecisionRepository
from app.modules.junction.domain import JunctionController, JunctionPolicy
from app.modules.junction.service import JunctionService
from app.modules.telemetry.adapters.sqlite_repo import (
    SqliteHeartbeatRepository,
    SqliteSensorRepository,
)
from app.modules.telemetry.rate_limit import HeartbeatRateLimiter
from app.modules.telemetry.service import TelemetryService
from app.modules.thresholds.adapters.sqlite_repo import SqliteThresholdRepository
from app.modules.thresholds.domain import Thresholds
from app.modules.thresholds.service import ThresholdService
from app.shared.clock import Clock, TrustedClock
from app.shared.database import Database
from app.shared.events import EventType
from app.shared.history_writer import HistoryWriter
from app.watchdog.runner import WatchdogRunner
from app.watchdog.sqlite_repo import SqliteClockAnomalyRepository


class Container:
    """The only place that connects services to their adapters."""

    def __init__(self, settings: Settings, source_clock: Clock) -> None:
        self._settings = settings
        self.clock = TrustedClock(source_clock, settings.clock_jump_threshold_s)
        self.writer = HistoryWriter()
        self.database = Database(settings.database_path)
        self._heartbeats = SqliteHeartbeatRepository(self.database)
        self._decisions = SqliteDecisionRepository(self.database)
        self._event_history = SqliteEventRepository(self.database)
        self.events = EventService(self.clock, self._event_history, self.writer)
        defaults = Thresholds(
            **{
                field.name: getattr(settings, field.name)
                for field in fields(Thresholds)
            }
        )
        self.health = self._create_health(defaults)
        self.alerts = AlertService(
            settings.fault_clear_after_s,
            self.clock,
            SqliteAlertRepository(self.database),
            self.writer,
            self.events,
        )
        self.telemetry = self._create_telemetry(settings)
        self.junction = self._create_junction(defaults)
        self.thresholds = ThresholdService(
            defaults,
            settings.rate_limit_window_s,
            SqliteThresholdRepository(self.database),
            self._prepare_thresholds,
            self.events,
        )
        self.watchdog = self._create_watchdog(settings)

    async def start(self) -> None:
        try:
            await self.thresholds.load()
            await self.telemetry.load()
            await self.alerts.load({sensor.id for sensor in self.telemetry.sensors()})
            last_recorded = await asyncio.to_thread(self._last_recorded_at)
        except Exception:
            self.database.close()
            raise
        self.events.record(EventType.SERVER_STARTED)
        self.watchdog.check_startup_clock(last_recorded)
        self.writer.start()
        self.watchdog.start()

    async def stop(self) -> None:
        await self.watchdog.stop()
        await self.writer.stop()
        await asyncio.to_thread(self.database.close)

    def _last_recorded_at(self) -> datetime | None:
        times = (
            self._heartbeats.last_recorded_at(),
            self._decisions.last_recorded_at(),
        )
        return max((time for time in times if time is not None), default=None)

    def _prepare_thresholds(self, thresholds: Thresholds) -> Callable[[], None]:
        # Both policies are checked before either is used.
        health_policy = _health_policy(thresholds)
        junction_policy = self._junction_policy(thresholds)

        def use() -> None:
            self.health.use_policy(health_policy)
            self.junction.use_policy(junction_policy)
            self.alerts.clear_after(thresholds.fault_clear_after_s)

        return use

    def _create_health(self, thresholds: Thresholds) -> HealthService:
        return HealthService(
            _health_policy(thresholds),
            self.clock,
            SqliteTransitionRepository(self.database),
            self.writer,
            self.events,
        )

    def _create_telemetry(self, settings: Settings) -> TelemetryService:
        return TelemetryService(
            self.clock,
            SqliteSensorRepository(self.database),
            self._heartbeats,
            self.writer,
            self.health,
            self.alerts,
            HeartbeatRateLimiter(
                settings.rate_limit_heartbeats, settings.rate_limit_window_s
            ),
            self.events,
        )

    def _junction_policy(self, thresholds: Thresholds) -> JunctionPolicy:
        return JunctionPolicy(
            emergency_unhealthy_ratio=thresholds.emergency_unhealthy_ratio,
            emergency_unhealthy_count=thresholds.emergency_unhealthy_count,
            recovery_healthy_ratio=thresholds.recovery_healthy_ratio,
            recovery_hold_s=thresholds.recovery_hold_s,
            max_evaluation_gap_s=self._settings.decision_valid_for_s,
        )

    def _create_junction(self, thresholds: Thresholds) -> JunctionService:
        return JunctionService(
            JunctionController(self._junction_policy(thresholds)),
            SensorHealthSource(self.telemetry, self.health),
            self.clock,
            self._decisions,
            self.writer,
            self._settings.decision_valid_for_s,
            self.events,
        )

    def _create_watchdog(self, settings: Settings) -> WatchdogRunner:
        return WatchdogRunner(
            self.clock,
            self.junction,
            SqliteClockAnomalyRepository(self.database),
            self.writer,
            settings.evaluation_interval_s,
            [
                (self._heartbeats, timedelta(days=settings.heartbeat_retention_days)),
                (self._event_history, timedelta(days=settings.event_retention_days)),
            ],
            self.events,
        )


def _health_policy(thresholds: Thresholds) -> HealthPolicy:
    return HealthPolicy(
        stale_after_s=thresholds.stale_after_s,
        flap_window_s=thresholds.flap_window_s,
        flap_transitions=thresholds.flap_transitions,
    )
