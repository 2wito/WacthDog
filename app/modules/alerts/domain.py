from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import uuid4

from app.shared.status import Fault, FaultCode
from app.shared.validation import require_finite, require_positive


class AlertNotFound(Exception):
    pass


@dataclass(frozen=True)
class Alert:
    id: str
    sensor_id: str
    fault: Fault
    raised_at: datetime
    acknowledged_at: datetime | None = None
    resolved_at: datetime | None = None

    @property
    def needs_attention(self) -> bool:
        """True while a UI should keep showing the alert to the user."""
        return self.acknowledged_at is None and self.resolved_at is None


class AlertBook:
    """Open fault alerts, at most one per sensor and fault code.

    Acknowledging only silences an alert. It never makes a sensor healthy and
    never affects the junction decision. An alert resolves by itself once the
    sensor has reported without that fault for `clear_after_s`. Silence does
    not resolve it.
    """

    def __init__(self, clear_after_s: float, open_alerts: Iterable[Alert] = ()) -> None:
        self._clear_after_s = require_positive(clear_after_s, "clear_after_s")
        self._open: dict[tuple[str, FaultCode], Alert] = {
            (alert.sensor_id, alert.fault.code): alert for alert in open_alerts
        }
        self._clear_since: dict[tuple[str, FaultCode], float] = {}

    def clear_after(self, seconds: float) -> None:
        self._clear_after_s = require_positive(seconds, "clear_after_s")

    def observe(
        self, sensor_id: str, fault: Fault | None, now: float, at: datetime
    ) -> list[Alert]:
        """Handle one heartbeat and return the alerts it raised or resolved.

        `now` is monotonic and drives the timing; `at` is UTC for display.
        """
        require_finite(now, "now")
        reported = (sensor_id, fault.code) if fault else None
        changed = []

        for key in self._keys_of(sensor_id):
            if key == reported:
                self._clear_since.pop(key, None)
            elif now - self._clear_since.setdefault(key, now) >= self._clear_after_s:
                changed.append(self._resolve(key, at))

        if fault and reported and reported not in self._open:
            alert = Alert(str(uuid4()), sensor_id, fault, raised_at=at)
            self._open[reported] = alert
            changed.append(alert)
        return changed

    def acknowledge(self, alert_id: str, at: datetime) -> Alert:
        """Safe to repeat: the first acknowledgement is kept."""
        for key, alert in self._open.items():
            if alert.id == alert_id:
                if alert.acknowledged_at is None:
                    alert = replace(alert, acknowledged_at=at)
                    self._open[key] = alert
                return alert
        raise AlertNotFound(alert_id)

    def forget(self, sensor_id: str, at: datetime) -> list[Alert]:
        """Resolve all alerts of a sensor that was removed."""
        return [self._resolve(key, at) for key in self._keys_of(sensor_id)]

    def open_alerts(self) -> list[Alert]:
        return list(self._open.values())

    def _keys_of(self, sensor_id: str) -> list[tuple[str, FaultCode]]:
        return [key for key in self._open if key[0] == sensor_id]

    def _resolve(self, key: tuple[str, FaultCode], at: datetime) -> Alert:
        self._clear_since.pop(key, None)
        return replace(self._open.pop(key), resolved_at=at)
