from app.modules.health.service import HealthService
from app.modules.junction.domain import SensorView
from app.modules.telemetry.service import TelemetryService


class SensorHealthSource:
    """Combines the sensor registry with sensor health for the junction."""

    def __init__(self, telemetry: TelemetryService, health: HealthService) -> None:
        self._telemetry = telemetry
        self._health = health

    def current_views(self) -> list[SensorView]:
        states = self._health.evaluate()
        return [
            SensorView(sensor.id, sensor.is_critical, states[sensor.id].is_healthy)
            for sensor in self._telemetry.sensors()
        ]
