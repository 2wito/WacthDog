import asyncio
from datetime import datetime, timedelta

from app.config import Settings
from app.modules.alerts.adapters.sqlite_repo import SqliteAlertRepository
from app.modules.alerts.service import AlertService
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
from app.shared.clock import Clock, TrustedClock
from app.shared.database import Database
from app.shared.history_writer import HistoryWriter
from app.watchdog.runner import WatchdogRunner
from app.watchdog.sqlite_repo import SqliteClockAnomalyRepository


class Container:
    """The only place that connects services to their adapters."""

    def __init__(self, settings: Settings, source_clock: Clock) -> None:
        self.clock = TrustedClock(source_clock, settings.clock_jump_threshold_s)
        self.writer = HistoryWriter()
        self.database = Database(settings.database_path)
        self._heartbeats = SqliteHeartbeatRepository(self.database)
        self._decisions = SqliteDecisionRepository(self.database)
        self.health = self._create_health(settings)
        self.alerts = AlertService(
            settings.fault_clear_after_s,
            self.clock,
            SqliteAlertRepository(self.database),
            self.writer,
        )
        self.telemetry = self._create_telemetry(settings)
        self.junction = self._create_junction(settings)
        self.watchdog = self._create_watchdog(settings)

    async def start(self) -> None:
        try:
            await self.telemetry.load()
            await self.alerts.load({sensor.id for sensor in self.telemetry.sensors()})
            last_recorded = await asyncio.to_thread(self._last_recorded_at)
        except Exception:
            self.database.close()
            raise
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

    def _create_health(self, settings: Settings) -> HealthService:
        policy = HealthPolicy(
            stale_after_s=settings.stale_after_s,
            flap_window_s=settings.flap_window_s,
            flap_transitions=settings.flap_transitions,
        )
        repository = SqliteTransitionRepository(self.database)
        return HealthService(policy, self.clock, repository, self.writer)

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
        )

    def _create_junction(self, settings: Settings) -> JunctionService:
        policy = JunctionPolicy(
            emergency_unhealthy_ratio=settings.emergency_unhealthy_ratio,
            recovery_healthy_ratio=settings.recovery_healthy_ratio,
            recovery_hold_s=settings.recovery_hold_s,
            max_evaluation_gap_s=settings.decision_valid_for_s,
        )
        return JunctionService(
            JunctionController(policy),
            SensorHealthSource(self.telemetry, self.health),
            self.clock,
            self._decisions,
            self.writer,
            settings.decision_valid_for_s,
        )

    def _create_watchdog(self, settings: Settings) -> WatchdogRunner:
        return WatchdogRunner(
            self.clock,
            self.junction,
            SqliteClockAnomalyRepository(self.database),
            self._heartbeats,
            self.writer,
            settings.evaluation_interval_s,
            timedelta(days=settings.heartbeat_retention_days),
        )
