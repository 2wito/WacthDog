from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from app.shared.validation import require_finite, require_positive


class Mode(StrEnum):
    SMART = "SMART"
    FIXED_TIME = "FIXED_TIME"


class Reason(StrEnum):
    STARTUP = "STARTUP"
    NO_SENSORS = "NO_SENSORS"
    CRITICAL_SENSOR_UNHEALTHY = "CRITICAL_SENSOR_UNHEALTHY"
    MAJORITY_UNHEALTHY = "MAJORITY_UNHEALTHY"
    RECOVERING = "RECOVERING"
    WATCHDOG_STALLED = "WATCHDOG_STALLED"
    HEALTHY = "HEALTHY"


@dataclass(frozen=True)
class SensorView:
    """All the junction needs to know about a sensor."""

    sensor_id: str
    is_critical: bool
    healthy: bool


@dataclass(frozen=True)
class Decision:
    mode: Mode
    reason: Reason
    unhealthy_sensor_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class DecisionRecord:
    """A decision as stored in the history."""

    mode: Mode
    reason: Reason
    unhealthy_sensor_ids: tuple[str, ...]
    decided_at: datetime


@dataclass(frozen=True)
class CurrentDecision(DecisionRecord):
    """A traffic light controller must fall back by itself after `valid_for_s`."""

    valid_for_s: float
    # Time left until SMART if nothing fails, or None if it is not counting.
    smart_in_s: float | None = None


@dataclass(frozen=True)
class JunctionPolicy:
    emergency_unhealthy_ratio: float
    recovery_healthy_ratio: float
    recovery_hold_s: float
    max_evaluation_gap_s: float
    emergency_unhealthy_count: int | None = None  # An additional trigger, if set.

    def __post_init__(self) -> None:
        for name in ("emergency_unhealthy_ratio", "recovery_healthy_ratio"):
            if require_positive(getattr(self, name), name) > 1:
                raise ValueError(f"{name} must not be greater than 1")
        if self.recovery_healthy_ratio <= 1 - self.emergency_unhealthy_ratio:
            raise ValueError("recovery and emergency thresholds overlap")
        if self.emergency_unhealthy_count is not None:
            require_positive(
                self.emergency_unhealthy_count, "emergency_unhealthy_count"
            )
        require_positive(self.recovery_hold_s, "recovery_hold_s")
        require_positive(self.max_evaluation_gap_s, "max_evaluation_gap_s")


class JunctionController:
    """Decides whether the smart traffic light can be trusted.

    Enters FIXED_TIME at once, and returns to SMART only after sensors were
    seen healthy for the whole hold time. Times are monotonic seconds.
    Not thread-safe: use from the event loop only.
    """

    def __init__(self, policy: JunctionPolicy) -> None:
        self._policy = policy
        self._mode = Mode.FIXED_TIME
        self._was_smart = False
        self._healthy_since: float | None = None
        self._last_evaluation: float | None = None

    def use_policy(self, policy: JunctionPolicy) -> None:
        """Keeps the mode. The next evaluation applies the new thresholds."""
        self._policy = policy

    def evaluate(self, sensors: Sequence[SensorView], now: float) -> Decision:
        require_finite(now, "now")
        self._distrust_unobserved_time(now)

        unhealthy = tuple(s.sensor_id for s in sensors if not s.healthy)
        emergency = self._emergency_reason(sensors, len(unhealthy))
        if emergency:
            self._mode = Mode.FIXED_TIME
            self._healthy_since = None
            return Decision(self._mode, emergency, unhealthy)

        if self._mode is Mode.FIXED_TIME:
            healthy_ratio = (len(sensors) - len(unhealthy)) / len(sensors)
            self._try_to_recover(healthy_ratio, now)
        return Decision(self._mode, self._calm_reason(), unhealthy)

    def smart_in_s(self, now: float) -> float | None:
        """Time left in the hold period, or None if it is not running."""
        if self._mode is Mode.SMART or self._healthy_since is None:
            return None
        return max(0.0, self._healthy_since + self._policy.recovery_hold_s - now)

    def _distrust_unobserved_time(self, now: float) -> None:
        """After a stalled loop nobody knows what happened, so start over."""
        last, self._last_evaluation = self._last_evaluation, now
        if last is not None and now - last > self._policy.max_evaluation_gap_s:
            self._mode = Mode.FIXED_TIME
            self._healthy_since = None

    def _emergency_reason(
        self, sensors: Sequence[SensorView], unhealthy_count: int
    ) -> Reason | None:
        if not sensors:
            return Reason.NO_SENSORS
        if any(s.is_critical and not s.healthy for s in sensors):
            return Reason.CRITICAL_SENSOR_UNHEALTHY
        if unhealthy_count / len(sensors) >= self._policy.emergency_unhealthy_ratio:
            return Reason.MAJORITY_UNHEALTHY
        count = self._policy.emergency_unhealthy_count
        if count is not None and unhealthy_count >= count:
            return Reason.MAJORITY_UNHEALTHY
        return None

    def _try_to_recover(self, healthy_ratio: float, now: float) -> None:
        if healthy_ratio < self._policy.recovery_healthy_ratio:
            self._healthy_since = None
            return
        if self._healthy_since is None:
            self._healthy_since = now
        if now - self._healthy_since >= self._policy.recovery_hold_s:
            self._mode = Mode.SMART
            self._was_smart = True

    def _calm_reason(self) -> Reason:
        if self._mode is Mode.SMART:
            return Reason.HEALTHY
        return Reason.RECOVERING if self._was_smart else Reason.STARTUP
