import math
from datetime import UTC, datetime


def require_finite(value: float, name: str) -> float:
    """Reject NaN and infinity, which would make every comparison unreliable."""
    try:
        is_finite = math.isfinite(value)
    except (TypeError, OverflowError) as error:
        raise ValueError(f"{name} must be a finite number") from error
    if not is_finite:
        raise ValueError(f"{name} must be a finite number, got {value}")
    return value


def require_positive(value: float, name: str) -> float:
    if require_finite(value, name) <= 0:
        raise ValueError(f"{name} must be greater than zero, got {value}")
    return value


def to_utc(time: datetime) -> datetime:
    if time.utcoffset() is None:
        raise ValueError("time must include a timezone")
    try:
        return time.astimezone(UTC)
    except OverflowError as error:
        raise ValueError("time is out of range") from error
