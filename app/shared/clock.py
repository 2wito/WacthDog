from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol


class Clock(Protocol):
    def monotonic(self) -> float:
        """Seconds that only move forward. Use for every duration."""
        ...

    def utc_now(self) -> datetime:
        """Timezone-aware UTC. Use for storage and display only."""
        ...


@dataclass(frozen=True)
class ClockAnomaly:
    detected_at: datetime
    jump_seconds: float


class TrustedClock:
    """UTC that ignores sudden changes to the system time.

    The system time is read once at startup and then advanced by the monotonic
    clock. `check()` compares the two: small changes are normal corrections and
    are adopted, large ones are rejected and reported.
    """

    def __init__(self, source: Clock, jump_threshold_s: float) -> None:
        self._source = source
        self._threshold = timedelta(seconds=jump_threshold_s)
        self._observed_offset = self._read_offset()
        self._trusted_offset = self._observed_offset
        self._last_returned: datetime | None = None

    def monotonic(self) -> float:
        return self._source.monotonic()

    def utc_now(self) -> datetime:
        now = self._trusted_offset + timedelta(seconds=self._source.monotonic())
        if self._last_returned is not None:
            now = max(now, self._last_returned)
        self._last_returned = now
        return now

    def check(self) -> ClockAnomaly | None:
        """Call regularly. Returns an anomaly once per jump."""
        offset = self._read_offset()
        change = offset - self._observed_offset
        self._observed_offset = offset

        if abs(change) > self._threshold:
            return ClockAnomaly(self.utc_now(), change.total_seconds())
        self._trusted_offset += change
        return None

    def check_against(self, last_recorded: datetime | None) -> ClockAnomaly | None:
        """Detect a startup time that is earlier than already stored data."""
        now = self.utc_now()
        if last_recorded is None or now >= last_recorded:
            return None
        return ClockAnomaly(now, (now - last_recorded).total_seconds())

    def _read_offset(self) -> datetime:
        """The UTC time at which the monotonic clock would have read zero."""
        wall = self._source.utc_now()
        if wall.utcoffset() != timedelta(0):
            raise ValueError("clock source must return timezone-aware UTC")
        return wall - timedelta(seconds=self._source.monotonic())
