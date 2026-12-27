import asyncio
import logging
from collections.abc import Mapping
from dataclasses import asdict
from typing import Any

from app.modules.thresholds.domain import Thresholds, change
from app.modules.thresholds.ports import ThresholdConsumer, ThresholdRepository
from app.shared.events import EventRecorder, EventType

logger = logging.getLogger(__name__)


class ThresholdService:
    """Changes thresholds without a restart. Sensors keep their live state."""

    def __init__(
        self,
        defaults: Thresholds,
        heartbeat_window_s: float,
        repository: ThresholdRepository,
        prepare: ThresholdConsumer,
        events: EventRecorder,
    ) -> None:
        self.defaults = defaults
        self.current = defaults
        self._heartbeat_window_s = heartbeat_window_s
        self._repository = repository
        self._prepare = prepare
        self._events = events
        self._lock = asyncio.Lock()

    async def load(self) -> None:
        """Restore the saved changes. Call once, before heartbeats arrive."""
        overrides = await asyncio.to_thread(self._repository.load)
        try:
            restored = self._change(self.defaults, overrides)
            self._prepare(restored)()
        except (TypeError, ValueError):
            # For example, .env changed and no longer fits the saved values.
            logger.exception("Saved settings are not valid, using the defaults")
            return
        self.current = restored

    async def update(self, changes: Mapping[str, Any]) -> Thresholds:
        # Shielded: a cancelled request must not save settings without using them.
        return await asyncio.shield(self._update(changes))

    async def reset(self) -> Thresholds:
        return await self.update(asdict(self.defaults))

    async def _update(self, changes: Mapping[str, Any]) -> Thresholds:
        async with self._lock:
            before = self.current
            after = self._change(before, changes)
            changed = _differences(before, after)
            if not changed:
                return before
            use = self._prepare(after)
            overrides = {
                name: new
                for name, (_, new) in _differences(self.defaults, after).items()
            }
            await asyncio.to_thread(self._repository.save, overrides)
            use()
            self.current = after
            self._events.record(EventType.SETTINGS_CHANGED, changes=changed)
            return after

    def _change(self, current: Thresholds, changes: Mapping[str, Any]) -> Thresholds:
        return change(current, changes, self.defaults, self._heartbeat_window_s)


def _differences(old: Thresholds, new: Thresholds) -> dict[str, list[Any]]:
    """Old and new value of everything that differs."""
    before, after = asdict(old), asdict(new)
    return {n: [before[n], after[n]] for n in before if before[n] != after[n]}
