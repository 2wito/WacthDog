from typing import Self

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, StrictFloat, StrictInt

from app.modules.thresholds.domain import LIMITS, Thresholds
from app.modules.thresholds.service import ThresholdService
from app.shared.api_security import ApiKeys


class ThresholdValues(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    stale_after_s: float
    flap_window_s: float
    flap_transitions: int
    emergency_unhealthy_ratio: float
    emergency_unhealthy_count: int | None
    recovery_healthy_ratio: float
    recovery_hold_s: float
    fault_clear_after_s: float


class ThresholdChanges(BaseModel):
    """Leave out what should not change. Only the count may be null."""

    model_config = ConfigDict(extra="forbid")

    stale_after_s: StrictFloat = 0
    flap_window_s: StrictFloat = 0
    flap_transitions: StrictInt = 0
    emergency_unhealthy_ratio: StrictFloat = 0
    emergency_unhealthy_count: StrictInt | None = None
    recovery_healthy_ratio: StrictFloat = 0
    recovery_hold_s: StrictFloat = 0
    fault_clear_after_s: StrictFloat = 0


class SettingsView(BaseModel):
    values: ThresholdValues
    defaults: ThresholdValues
    limits: dict[str, tuple[float, float]]

    @classmethod
    def of(cls, values: Thresholds, defaults: Thresholds) -> Self:
        return cls(
            values=ThresholdValues.model_validate(values),
            defaults=ThresholdValues.model_validate(defaults),
            limits=LIMITS,
        )


def create_router(thresholds: ThresholdService, keys: ApiKeys) -> APIRouter:
    router = APIRouter(prefix="/api/v1/settings", tags=["settings"])

    @router.get("", dependencies=[Depends(keys.require_any)])
    async def get_settings() -> SettingsView:
        return SettingsView.of(thresholds.current, thresholds.defaults)

    @router.patch("", dependencies=[Depends(keys.require_admin)])
    async def change_settings(body: ThresholdChanges) -> SettingsView:
        """Takes effect at once and is kept after a restart."""
        changed = await thresholds.update(body.model_dump(exclude_unset=True))
        return SettingsView.of(changed, thresholds.defaults)

    @router.delete("", dependencies=[Depends(keys.require_admin)])
    async def reset_settings() -> SettingsView:
        """Return to the values from the server's configuration."""
        changed = await thresholds.reset()
        return SettingsView.of(changed, thresholds.defaults)

    return router
