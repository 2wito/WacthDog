import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

from app.shared.status import Fault
from app.shared.validation import require_finite

SENSOR_ID_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}"
MAX_TYPE_LENGTH = 64
MAX_NAME_LENGTH = 64
MAX_METRICS = 50
MAX_METRIC_NAME_LENGTH = 64


class SensorAlreadyExists(Exception):
    pass


class SensorNotFound(Exception):
    pass


class RateLimited(Exception):
    def __init__(self, retry_after_s: float) -> None:
        super().__init__(f"retry after {retry_after_s} seconds")
        self.retry_after_s = retry_after_s


@dataclass(frozen=True)
class Sensor:
    id: str
    type: str
    is_critical: bool = False
    name: str = ""  # For people. Unlike the id it can change. Defaults to the id.

    def __post_init__(self) -> None:
        # The id is part of the URL, so only safe characters are allowed.
        if not re.fullmatch(SENSOR_ID_PATTERN, self.id):
            raise ValueError("sensor id must match " + SENSOR_ID_PATTERN)
        if not self.type.strip():
            raise ValueError("sensor type must be visible text")
        _check_text(self.type, "sensor type", MAX_TYPE_LENGTH)
        _check_text(self.name, "sensor name", MAX_NAME_LENGTH)
        object.__setattr__(self, "name", self.name.strip() or self.id)


def _check_text(text: str, field_name: str, max_length: int) -> None:
    if not text.isprintable():
        raise ValueError(f"{field_name} must be visible text")
    if len(text) > max_length:
        raise ValueError(f"{field_name} is longer than {max_length}")


@dataclass(frozen=True)
class Heartbeat:
    """`received_at` is ours; `sent_at` is the sensor's claim, for diagnostics."""

    sensor_id: str
    received_at: datetime
    fault: Fault | None = None
    sent_at: datetime | None = None
    metrics: dict[str, float] = field(default_factory=dict)


def check_metrics(metrics: Mapping[str, float]) -> dict[str, float]:
    if len(metrics) > MAX_METRICS:
        raise ValueError(f"at most {MAX_METRICS} metrics are allowed")
    for name, value in metrics.items():
        if not 1 <= len(name) <= MAX_METRIC_NAME_LENGTH:
            raise ValueError("metric name is empty or too long")
        if isinstance(value, bool):
            raise ValueError(f"metric {name} must be a number")
        require_finite(value, f"metric {name}")
    return dict(metrics)
