import math


def require_finite(value: float, name: str) -> float:
    """Reject NaN and infinity, which would make every comparison unreliable."""
    if not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number, got {value}")
    return value


def require_positive(value: float, name: str) -> float:
    if require_finite(value, name) <= 0:
        raise ValueError(f"{name} must be greater than zero, got {value}")
    return value
