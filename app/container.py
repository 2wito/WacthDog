import asyncio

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


class Container:
    """The only place that connects services to their adapters."""

    def __init__(self, settings: Settings, source_clock: Clock) -> None:
        self.clock = TrustedClock(source_clock, settings.clock_jump_threshold_s)
        self.writer = HistoryWriter()
        self.database = Database(settings.database_path)
        self.health = self._create_health(settings)
        self.alerts = AlertService(
            settings.fault_clear_after_s,
            self.clock,
            SqliteAlertRepository(self.database),
            self.writer,
        )
        self.telemetry = self._create_telemetry(settings)
        self.junction = self._create_junction(settings)

    async def start(self) -> None:
        try:
            await self.telemetry.load()
            await self.alerts.load({sensor.id for sensor in self.telemetry.sensors()})
        except Exception:
            self.database.close()
            raise
        self.writer.start()

    async def stop(self) -> None:
        await self.writer.stop()
        await asyncio.to_thread(self.database.close)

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
            SqliteHeartbeatRepository(self.database),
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
            SqliteDecisionRepository(self.database),
            self.writer,
            settings.decision_valid_for_s,
        )
