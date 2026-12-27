from typing import Protocol

from app.modules.alerts.domain import Alert


class AlertRepository(Protocol):
    def save(self, alert: Alert) -> None:
        """Insert the alert, or replace the stored one with the same id."""
        ...

    def list_open(self) -> list[Alert]: ...
