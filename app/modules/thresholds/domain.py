from collections.abc import Mapping
from dataclasses import dataclass, fields, replace
from enum import StrEnum
from typing import Any

from app.shared.validation import require_finite


class Problem(StrEnum):
    OUT_OF_RANGE = "OUT_OF_RANGE"
    RECOVERY_TOO_LOW = "RECOVERY_TOO_LOW"
    FLAP_WINDOW_TOO_SHORT = "FLAP_WINDOW_TOO_SHORT"
    STALE_TOO_SHORT = "STALE_TOO_SHORT"


class InvalidThresholds(ValueError):
    def __init__(self, problem: Problem, message: str, field: str | None = None):
        super().__init__(message)
        self.problem = problem
        self.field = field


@dataclass(frozen=True)
class Thresholds:
    """What the user may change while the server runs."""

    stale_after_s: float
    flap_window_s: float
    flap_transitions: int
    emergency_unhealthy_ratio: float
    emergency_unhealthy_count: int | None  # An additional trigger, if set.
    recovery_healthy_ratio: float
    recovery_hold_s: float
    fault_clear_after_s: float


# Values outside these would in effect switch the monitoring off.
LIMITS: dict[str, tuple[float, float]] = {
    "stale_after_s": (1, 300),
    "flap_window_s": (5, 3600),
    "flap_transitions": (2, 20),
    "emergency_unhealthy_ratio": (0.01, 1),
    "emergency_unhealthy_count": (1, 10_000),
    "recovery_healthy_ratio": (0.01, 1),
    "recovery_hold_s": (1, 3600),
    "fault_clear_after_s": (1, 3600),
}
OPTIONAL = {"emergency_unhealthy_count"}
NAMES = {field.name for field in fields(Thresholds)}


def change(
    current: Thresholds,
    changes: Mapping[str, Any],
    defaults: Thresholds,
    heartbeat_window_s: float,
) -> Thresholds:
    """Return the changed thresholds, or raise InvalidThresholds.

    The defaults come from the server's configuration, so returning to them is
    allowed even outside the limits.
    """
    for name, value in changes.items():
        if name not in NAMES or value != getattr(defaults, name):
            _check_range(name, value)
    changed = replace(current, **changes)
    _check_together(changed, heartbeat_window_s)
    return changed


def _check_range(name: str, value: Any) -> None:
    if name not in NAMES:
        raise InvalidThresholds(Problem.OUT_OF_RANGE, f"unknown setting {name}")
    if value is None and name in OPTIONAL:
        return
    low, high = LIMITS[name]
    try:
        is_valid = low <= require_finite(value, name) <= high
    except ValueError:
        is_valid = False
    if not is_valid:
        message = f"{name} must be between {low} and {high}"
        raise InvalidThresholds(Problem.OUT_OF_RANGE, message, name)


def _check_together(values: Thresholds, heartbeat_window_s: float) -> None:
    if values.recovery_healthy_ratio <= 1 - values.emergency_unhealthy_ratio:
        raise InvalidThresholds(
            Problem.RECOVERY_TOO_LOW,
            "recovery_healthy_ratio must be greater than 1 - emergency_unhealthy_ratio",
            "recovery_healthy_ratio",
        )
    shortest_span = (values.flap_transitions - 1) // 2 * values.stale_after_s
    if values.flap_window_s <= shortest_span:
        raise InvalidThresholds(
            Problem.FLAP_WINDOW_TOO_SHORT,
            f"flap_window_s must be greater than {shortest_span}",
            "flap_window_s",
        )
    if values.stale_after_s <= heartbeat_window_s:
        raise InvalidThresholds(
            Problem.STALE_TOO_SHORT,
            f"stale_after_s must be greater than {heartbeat_window_s}",
            "stale_after_s",
        )
