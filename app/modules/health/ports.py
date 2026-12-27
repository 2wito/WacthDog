from typing import Protocol

from app.modules.health.domain import StateChange


class TransitionRepository(Protocol):
    def add(self, change: StateChange) -> None: ...
