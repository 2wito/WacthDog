import asyncio
from collections.abc import Mapping
from datetime import datetime

from app.modules.telemetry.domain import (
    Heartbeat,
    RateLimited,
    Sensor,
    SensorAlreadyExists,
    SensorNotFound,
    check_metrics,
    to_utc,
)
from app.modules.telemetry.ports import (
    FaultObserver,
    HealthTracker,
    HeartbeatRepository,
    SensorRepository,
)
from app.modules.telemetry.rate_limit import HeartbeatRateLimiter
from app.shared.clock import Clock
from app.shared.history_writer import HistoryWriter
from app.shared.status import ReportedStatus, resolve_fault


class TelemetryService:
    """Sensor registry and heartbeat ingestion.

    Methods that change live state after an `await` do so in one uninterrupted
    step, so heartbeats and evaluations never see a half-registered sensor.
    """

    def __init__(
        self,
        clock: Clock,
        sensors: SensorRepository,
        heartbeats: HeartbeatRepository,
        writer: HistoryWriter,
        health: HealthTracker,
        faults: FaultObserver,
        limiter: HeartbeatRateLimiter,
    ) -> None:
        self._clock = clock
        self._sensor_repository = sensors
        self._heartbeat_repository = heartbeats
        self._writer = writer
        self._health = health
        self._faults = faults
        self._limiter = limiter
        self._sensors: dict[str, Sensor] = {}
        self._registry_lock = asyncio.Lock()

    async def load(self) -> None:
        """Restore registered sensors. Call once, before heartbeats arrive."""
        for sensor in await asyncio.to_thread(self._sensor_repository.list_all):
            self._activate(sensor)

    async def register(self, sensor: Sensor) -> None:
        # Shielded: a cancelled request must not leave a sensor that is stored
        # but not monitored.
        await asyncio.shield(self._register(sensor))

    async def remove(self, sensor_id: str) -> None:
        await asyncio.shield(self._remove(sensor_id))

    async def _register(self, sensor: Sensor) -> None:
        async with self._registry_lock:
            if sensor.id in self._sensors:
                raise SensorAlreadyExists(sensor.id)
            await asyncio.to_thread(self._sensor_repository.add, sensor)
            self._activate(sensor)

    async def _remove(self, sensor_id: str) -> None:
        async with self._registry_lock:
            self._require_registered(sensor_id)
            await asyncio.to_thread(self._sensor_repository.remove, sensor_id)
            del self._sensors[sensor_id]
            self._health.untrack(sensor_id)
            self._faults.forget(sensor_id)
            self._limiter.forget(sensor_id)

    def ingest(
        self,
        sensor_id: str,
        status: ReportedStatus,
        fault_code: str | None = None,
        fault_message: str | None = None,
        sent_at: datetime | None = None,
        metrics: Mapping[str, float] | None = None,
    ) -> Heartbeat:
        """Deliberately not async: nothing can interleave with it."""
        self._require_registered(sensor_id)
        heartbeat = Heartbeat(
            sensor_id=sensor_id,
            received_at=self._clock.utc_now(),
            fault=resolve_fault(status, fault_code, fault_message),
            sent_at=to_utc(sent_at) if sent_at else None,
            metrics=check_metrics(metrics or {}),
        )
        self._apply(heartbeat, self._clock.monotonic())
        self._writer.submit(self._heartbeat_repository.add, heartbeat)
        return heartbeat

    def sensors(self) -> list[Sensor]:
        return list(self._sensors.values())

    def _apply(self, heartbeat: Heartbeat, now: float) -> None:
        """Update live state, unless the sensor sends too often."""
        sensor_id = heartbeat.sensor_id
        wait = self._limiter.try_acquire(sensor_id, now)
        if wait > 0:
            raise RateLimited(wait)
        status = ReportedStatus.FAULT if heartbeat.fault else ReportedStatus.OK
        if self._health.record_heartbeat(sensor_id, status, now):
            self._faults.observe(sensor_id, heartbeat.fault, now)

    def _activate(self, sensor: Sensor) -> None:
        self._sensors[sensor.id] = sensor
        self._health.track(sensor.id)

    def _require_registered(self, sensor_id: str) -> None:
        if sensor_id not in self._sensors:
            raise SensorNotFound(sensor_id)
