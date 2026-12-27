from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.modules.health.domain import SensorState
from app.modules.health.service import HealthService
from app.modules.telemetry.service import TelemetryService
from app.shared.api_security import ApiKeys


class SensorHealthView(BaseModel):
    sensor_id: str
    name: str
    type: str
    is_critical: bool
    state: SensorState
    healthy: bool
    seconds_since_heartbeat: float | None


def create_router(
    telemetry: TelemetryService, health: HealthService, keys: ApiKeys
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/sensors", tags=["sensors"])

    @router.get("/health", dependencies=[Depends(keys.require_any)])
    async def get_sensor_health() -> list[SensorHealthView]:
        states = health.evaluate()
        return [
            SensorHealthView(
                sensor_id=sensor.id,
                name=sensor.name,
                type=sensor.type,
                is_critical=sensor.is_critical,
                state=states[sensor.id],
                healthy=states[sensor.id].is_healthy,
                seconds_since_heartbeat=health.seconds_since_heartbeat(sensor.id),
            )
            for sensor in telemetry.sensors()
        ]

    return router
