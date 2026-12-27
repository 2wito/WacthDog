import math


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
