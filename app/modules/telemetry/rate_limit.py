from app.shared.sliding_window import SlidingWindow


class HeartbeatRateLimiter:
    """Limits heartbeats per sensor. Times are monotonic seconds.

    Call only for registered sensors, so that made-up ids cannot use memory.
    """

    def __init__(self, limit: int, window_s: float) -> None:
        self._limit = limit
        self._window_s = window_s
        self._windows: dict[str, SlidingWindow] = {}

    def try_acquire(self, sensor_id: str, now: float) -> float:
        """Return 0 if allowed, otherwise how many seconds to wait."""
        window = self._windows.get(sensor_id)
        if window is None:
            window = SlidingWindow(window_s=self._window_s, limit=self._limit)
            self._windows[sensor_id] = window
        wait = window.seconds_until_free(now)
        if wait == 0:
            window.add(now)
        return wait

    def forget(self, sensor_id: str) -> None:
        self._windows.pop(sensor_id, None)
