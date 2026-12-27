from typing import Annotated, Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Seconds = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Ratio = Annotated[float, Field(gt=0, le=1)]
PositiveInt = Annotated[int, Field(gt=0)]


class Settings(BaseSettings):
    """Safety thresholds. Override with WATCHDOG_* environment variables."""

    model_config = SettingsConfigDict(env_prefix="WATCHDOG_", frozen=True)

    database_path: str = Field(default="watchdog.db", min_length=1)

    evaluation_interval_s: Seconds = 1.0
    stale_after_s: Seconds = 5.0
    flap_window_s: Seconds = 60.0
    flap_transitions: PositiveInt = 4
    emergency_unhealthy_ratio: Ratio = 0.5
    recovery_healthy_ratio: Ratio = 0.7
    recovery_hold_s: Seconds = 60.0
    decision_valid_for_s: Seconds = 3.0
    clock_jump_threshold_s: Seconds = 2.0
    heartbeat_retention_days: PositiveInt = 7
    fault_clear_after_s: Seconds = 60.0
    rate_limit_heartbeats: PositiveInt = 10
    rate_limit_window_s: Seconds = 1.0

    @model_validator(mode="after")
    def _values_work_together(self) -> Self:
        # Otherwise every decision would expire before the next one arrives.
        if self.decision_valid_for_s <= self.evaluation_interval_s:
            raise ValueError(
                "decision_valid_for_s must be greater than evaluation_interval_s"
            )
        # Otherwise the junction could qualify for both modes at once.
        if self.recovery_healthy_ratio <= 1 - self.emergency_unhealthy_ratio:
            raise ValueError(
                "recovery_healthy_ratio must be greater than "
                "1 - emergency_unhealthy_ratio"
            )
        # Otherwise a rate-limited sensor could wait long enough to go stale.
        if self.rate_limit_window_s >= self.stale_after_s:
            raise ValueError("rate_limit_window_s must be less than stale_after_s")
        return self
