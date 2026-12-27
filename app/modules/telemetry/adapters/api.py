from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    StrictBool,
    StrictFloat,
    model_validator,
)

from app.modules.telemetry.domain import Sensor, check_metrics
from app.modules.telemetry.service import TelemetryService
from app.shared.api_security import ApiKeys
from app.shared.status import ReportedStatus
from app.shared.validation import to_utc


class SensorBody(BaseModel):
    # A misspelled is_critical must fail, not create an ordinary sensor.
    model_config = ConfigDict(extra="forbid")

    id: str
    type: str
    is_critical: StrictBool = False
    name: str = ""

    @model_validator(mode="after")
    def _follows_domain_rules(self) -> "SensorBody":
        self.to_domain()
        return self

    def to_domain(self) -> Sensor:
        return Sensor(self.id, self.type, self.is_critical, self.name)


class SensorChanges(BaseModel):
    """Leave out what should not change. An empty name returns to the id."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    type: str | None = None
    is_critical: StrictBool | None = None

    @model_validator(mode="after")
    def _follows_domain_rules(self) -> "SensorChanges":
        Sensor("any", "any" if self.type is None else self.type, name=self.name or "")
        return self


class SensorView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    type: str
    is_critical: bool
    name: str


class HeartbeatBody(BaseModel):
    """Unknown fields are ignored, so newer sensors can still report faults."""

    status: ReportedStatus
    fault_code: str | None = None
    fault_message: str | None = None
    sent_at: Annotated[AwareDatetime, AfterValidator(to_utc)] | None = None
    metrics: Annotated[dict[str, StrictFloat], AfterValidator(check_metrics)] = {}


class HeartbeatAccepted(BaseModel):
    sensor_id: str
    received_at: datetime


def create_router(telemetry: TelemetryService, keys: ApiKeys) -> APIRouter:
    router = APIRouter(prefix="/api/v1/sensors", tags=["sensors"])

    @router.post("", status_code=201, dependencies=[Depends(keys.require_admin)])
    async def register_sensor(body: SensorBody) -> SensorView:
        sensor = body.to_domain()
        await telemetry.register(sensor)
        return SensorView.model_validate(sensor)

    @router.patch("/{sensor_id}", dependencies=[Depends(keys.require_admin)])
    async def update_sensor(sensor_id: str, body: SensorChanges) -> SensorView:
        """The id cannot change, because the sensor sends to it."""
        sensor = await telemetry.update(
            sensor_id, body.name, body.type, body.is_critical
        )
        return SensorView.model_validate(sensor)

    @router.delete(
        "/{sensor_id}", status_code=204, dependencies=[Depends(keys.require_admin)]
    )
    async def remove_sensor(sensor_id: str) -> Response:
        await telemetry.remove(sensor_id)
        return Response(status_code=204)

    @router.post(
        "/{sensor_id}/heartbeats",
        status_code=202,
        dependencies=[Depends(keys.require_sensor)],
    )
    async def send_heartbeat(sensor_id: str, body: HeartbeatBody) -> HeartbeatAccepted:
        heartbeat = telemetry.ingest(
            sensor_id,
            body.status,
            fault_code=body.fault_code,
            fault_message=body.fault_message,
            sent_at=body.sent_at,
            metrics=body.metrics,
        )
        return HeartbeatAccepted(
            sensor_id=heartbeat.sensor_id, received_at=heartbeat.received_at
        )

    return router
