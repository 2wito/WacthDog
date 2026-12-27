from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from app.modules.junction.domain import Mode, Reason
from app.modules.junction.service import MAX_HISTORY, JunctionService
from app.shared.api_security import ApiKeys


class DecisionView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    mode: Mode
    reason: Reason
    unhealthy_sensor_ids: list[str]
    decided_at: datetime


class CurrentDecisionView(DecisionView):
    """Switch to the fixed timer if no newer decision arrives in time."""

    valid_for_seconds: float
    smart_in_seconds: float | None = Field(
        description="Until SMART if nothing fails. Null when not counting down."
    )


def create_router(junction: JunctionService, keys: ApiKeys) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/junction",
        tags=["junction"],
        dependencies=[Depends(keys.require_any)],
    )

    @router.get("/decision")
    async def get_decision(response: Response) -> CurrentDecisionView:
        response.headers["Cache-Control"] = "no-store"
        current = junction.current()
        return CurrentDecisionView(
            mode=current.mode,
            reason=current.reason,
            unhealthy_sensor_ids=list(current.unhealthy_sensor_ids),
            decided_at=current.decided_at,
            valid_for_seconds=current.valid_for_s,
            smart_in_seconds=current.smart_in_s,
        )

    @router.get("/decisions")
    async def list_mode_changes(
        limit: Annotated[int, Query(ge=1, le=MAX_HISTORY)] = 50,
    ) -> list[DecisionView]:
        """Newest first."""
        records = await junction.history(limit)
        return [DecisionView.model_validate(record) for record in records]

    return router
