from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel

from app.modules.junction.service import JunctionService
from app.shared.history_writer import HistoryWriter
from app.watchdog.runner import WatchdogRunner


class SystemHealth(BaseModel):
    """Public, so it must not reveal anything about the sensors."""

    status: Literal["ok", "degraded", "stalled"]
    seconds_since_evaluation: float | None
    lost_writes: int
    clock_anomalies: int


def create_router(
    junction: JunctionService, writer: HistoryWriter, watchdog: WatchdogRunner
) -> APIRouter:
    router = APIRouter(tags=["system"])

    @router.get("/health", responses={503: {"model": SystemHealth}})
    async def get_system_health(response: Response) -> SystemHealth:
        """503 means decisions stopped. Lost history alone is only degraded."""
        if junction.is_stalled:
            response.status_code = 503
        return SystemHealth(
            status=_status(junction, writer),
            seconds_since_evaluation=junction.seconds_since_evaluation,
            lost_writes=writer.lost_writes,
            clock_anomalies=watchdog.anomaly_count,
        )

    return router


def _status(
    junction: JunctionService, writer: HistoryWriter
) -> Literal["ok", "degraded", "stalled"]:
    if junction.is_stalled:
        return "stalled"
    return "ok" if writer.is_healthy else "degraded"
