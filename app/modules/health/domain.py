from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from app.shared.sliding_window import SlidingWindow
from app.shared.status import ReportedStatus
from app.shared.validation import require_finite, require_positive


class SensorState(StrEnum):
    UNKNOWN = "UNKNOWN"
    FAULTY = "FAULTY"
    FLAPPING = "FLAPPING"
    STALE = "STALE"
    ONLINE = "ONLINE"

    @property
    def is_healthy(self) -> bool:
        return self is SensorState.ONLINE


@dataclass(frozen=True)
class StateChange:
    sensor_id: str
    previous: SensorState
    state: SensorState
    changed_at: datetime


@dataclass(frozen=True)
class HealthPolicy:
    stale_after_s: float
    flap_window_s: float
    flap_transitions: int

    def __post_init__(self) -> None:
        require_positive(self.stale_after_s, "stale_after_s")
        require_positive(self.flap_window_s, "flap_window_s")
        require_positive(self.flap_transitions, "flap_transitions")
        # Each gap needs a full stale period, so a shorter window never fills.
        shortest_span = (self.flap_transitions - 1) // 2 * self.stale_after_s
        if self.flap_window_s <= shortest_span:
            raise ValueError(
                f"flap_window_s must be greater than {shortest_span} "
                "or flapping could never be detected"
            )


class SensorHealth:
    """Tracks one sensor. All times are monotonic seconds.

    Not thread-safe: use from the event loop only.
    """

    def __init__(self, policy: HealthPolicy) -> None:
        self._policy = policy
        self._last_seen: float | None = None
        self._last_status = ReportedStatus.OK
        self._connected = False
        self._transitions = SlidingWindow(
            window_s=policy.flap_window_s, limit=policy.flap_transitions
        )

    def use_policy(self, policy: HealthPolicy) -> None:
        self._policy = policy
        self._transitions = self._transitions.resized(
            policy.flap_window_s, policy.flap_transitions
        )

    def record_heartbeat(self, now: float, status: ReportedStatus) -> bool:
        """Return False if a newer heartbeat was already recorded."""
        require_finite(now, "now")
        status = ReportedStatus(status)
        if self._last_seen is not None:
            if now < self._last_seen:
                return False
            self._note_disconnect(now)
            if not self._connected:
                self._transitions.add(now)
        self._connected = True
        self._last_seen = now
        self._last_status = status
        return True

    def evaluate(self, now: float) -> SensorState:
        require_finite(now, "now")
        if self._last_seen is None:
            return SensorState.UNKNOWN
        self._note_disconnect(now)

        if self._connected and self._last_status is ReportedStatus.FAULT:
            return SensorState.FAULTY
        if self._transitions.is_full(now):
            return SensorState.FLAPPING
        if not self._connected:
            return SensorState.STALE
        return SensorState.ONLINE

    def seconds_since_heartbeat(self, now: float) -> float | None:
        return None if self._last_seen is None else max(0.0, now - self._last_seen)

    def _note_disconnect(self, now: float) -> None:
        """Record a gap once, at the moment it began rather than when noticed."""
        if not self._connected or self._last_seen is None:
            return
        if now - self._last_seen > self._policy.stale_after_s:
            self._transitions.add(self._last_seen + self._policy.stale_after_s)
            self._connected = False
