from collections.abc import Callable
from typing import Any, Protocol

from app.modules.thresholds.domain import Thresholds


class ThresholdRepository(Protocol):
    """Stores only what the user changed, so new defaults still take effect."""

    def load(self) -> dict[str, Any]: ...

    def save(self, overrides: dict[str, Any]) -> None: ...


class ThresholdConsumer(Protocol):
    def __call__(self, thresholds: Thresholds) -> Callable[[], None]:
        """Check the thresholds, and return a function that puts them to use."""
        ...
