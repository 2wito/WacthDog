import asyncio
from collections import deque
from collections.abc import Collection

from app.modules.alerts.domain import Alert, AlertBook, AlertNotFound
from app.modules.alerts.ports import AlertRepository
from app.shared.clock import Clock
from app.shared.history_writer import HistoryWriter
from app.shared.status import Fault

RECENTLY_RESOLVED = 100


class AlertService:
    def __init__(
        self,
        clear_after_s: float,
        clock: Clock,
        repository: AlertRepository,
        writer: HistoryWriter,
    ) -> None:
        self._clear_after_s = clear_after_s
        self._clock = clock
        self._repository = repository
        self._writer = writer
        self._book = AlertBook(clear_after_s)
        self._resolved: deque[Alert] = deque(maxlen=RECENTLY_RESOLVED)

    async def load(self, sensor_ids: Collection[str]) -> None:
        """Restore open alerts. Call once, before heartbeats arrive.

        Alerts of sensors that no longer exist are closed, since no heartbeat
        would ever resolve them.
        """
        open_alerts = await asyncio.to_thread(self._repository.list_open)
        self._book = AlertBook(self._clear_after_s, open_alerts)
        for sensor_id in {alert.sensor_id for alert in open_alerts} - set(sensor_ids):
            self.forget(sensor_id)

    def observe(self, sensor_id: str, fault: Fault | None, now: float) -> None:
        at = self._clock.utc_now()
        self._save(self._book.observe(sensor_id, fault, now=now, at=at))

    def forget(self, sensor_id: str) -> None:
        self._save(self._book.forget(sensor_id, self._clock.utc_now()))

    def acknowledge(self, alert_id: str) -> Alert:
        try:
            alert = self._book.acknowledge(alert_id, self._clock.utc_now())
        except AlertNotFound:
            # The user may click just as the alert resolves by itself.
            for resolved in self._resolved:
                if resolved.id == alert_id:
                    return resolved
            raise
        self._save([alert])
        return alert

    def open_alerts(self) -> list[Alert]:
        return self._book.open_alerts()

    def _save(self, alerts: list[Alert]) -> None:
        for alert in alerts:
            if alert.resolved_at is not None:
                self._resolved.append(alert)
            self._writer.submit(self._repository.save, alert)
