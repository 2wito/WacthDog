from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.modules.alerts.domain import Alert
from app.modules.alerts.service import AlertService
from app.shared.api_security import ApiKeys
from app.shared.status import FaultCode


class AlertView(BaseModel):
    """`fault_message` comes from the sensor: show it as text, never as HTML."""

    id: str
    sensor_id: str
    fault_code: FaultCode
    fault_message: str
    raised_at: datetime
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    needs_attention: bool

    @classmethod
    def from_domain(cls, alert: Alert) -> "AlertView":
        return cls(
            id=alert.id,
            sensor_id=alert.sensor_id,
            fault_code=alert.fault.code,
            fault_message=alert.fault.message,
            raised_at=alert.raised_at,
            acknowledged_at=alert.acknowledged_at,
            resolved_at=alert.resolved_at,
            needs_attention=alert.needs_attention,
        )


def create_router(alerts: AlertService, keys: ApiKeys) -> APIRouter:
    router = APIRouter(prefix="/api/v1/alerts", tags=["alerts"])

    @router.get("", dependencies=[Depends(keys.require_any)])
    async def list_open_alerts() -> list[AlertView]:
        return [AlertView.from_domain(alert) for alert in alerts.open_alerts()]

    @router.post("/{alert_id}/acknowledge", dependencies=[Depends(keys.require_admin)])
    async def acknowledge_alert(alert_id: str) -> AlertView:
        """Silence an alert. The sensor stays unhealthy until it recovers."""
        return AlertView.from_domain(alerts.acknowledge(alert_id))

    return router
