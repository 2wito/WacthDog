import asyncio
import logging
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)


class HistoryWriter:
    """Writes to storage in the background, in order.

    Live decisions must not wait for the disk, so `submit` never blocks and
    never raises. If storage is down or too slow, writes are lost and counted.
    """

    def __init__(self, max_pending: int = 1000) -> None:
        self._queue: asyncio.Queue[tuple[Callable[..., Any], tuple[Any, ...]]] = (
            asyncio.Queue(max_pending)
        )
        self._task: asyncio.Task[None] | None = None
        self.is_healthy = True
        self.lost_writes = 0

    def submit(self, operation: Callable[..., Any], *args: Any) -> None:
        try:
            self._queue.put_nowait((operation, args))
        except asyncio.QueueFull:
            self._record_loss("Storage is too slow, writes are being dropped")

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    async def flush(self) -> None:
        """Wait until everything submitted so far was attempted."""
        await self._queue.join()

    async def stop(self, timeout_s: float = 5.0) -> None:
        if self._task is None:
            return
        try:
            await asyncio.wait_for(self.flush(), timeout_s)
        except TimeoutError:
            logger.error("Stopped with %d unwritten records", self._queue.qsize())
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)
        self._task = None

    async def _run(self) -> None:
        while True:
            operation, args = await self._queue.get()
            try:
                await asyncio.to_thread(operation, *args)
                self._record_success()
            except Exception:
                # One bad write must not stop the ones after it.
                self._record_loss("Writing to storage failed", exc_info=True)
            finally:
                self._queue.task_done()

    def _record_success(self) -> None:
        if not self.is_healthy:
            logger.info("Storage works again, %d writes were lost", self.lost_writes)
        self.is_healthy = True

    def _record_loss(self, message: str, exc_info: bool = False) -> None:
        if self.is_healthy:
            # Only the first failure is logged, or an outage would flood the log.
            logger.error(message, exc_info=exc_info)
        self.is_healthy = False
        self.lost_writes += 1
