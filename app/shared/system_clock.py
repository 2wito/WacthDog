import time
from datetime import UTC, datetime


class SystemClock:
    """The operating system's clocks. Wrap in TrustedClock before use."""

    def monotonic(self) -> float:
        return time.monotonic()

    def utc_now(self) -> datetime:
        return datetime.now(UTC)
