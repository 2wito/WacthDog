from collections import deque

from app.shared.validation import require_finite, require_positive


class SlidingWindow:
    """Tells whether `limit` events happened in the last `window_s` seconds.

    Only the newest `limit` events can matter, so memory stays bounded.
    """

    def __init__(self, window_s: float, limit: int) -> None:
        self._window_s = require_positive(window_s, "window_s")
        self._limit = int(require_positive(limit, "limit"))
        self._events: deque[float] = deque(maxlen=self._limit)

    def add(self, time: float) -> None:
        require_finite(time, "time")
        if self._events:
            # Events may be processed slightly out of order.
            time = max(time, self._events[-1])
        self._events.append(time)

    def resized(self, window_s: float, limit: int) -> "SlidingWindow":
        """A window with other limits and the same events."""
        window = SlidingWindow(window_s, limit)
        window._events.extend(self._events)
        return window

    def is_full(self, now: float) -> bool:
        return self.seconds_until_free(now) > 0

    def seconds_until_free(self, now: float) -> float:
        """Zero when another event fits in the window."""
        require_finite(now, "now")
        if len(self._events) < self._limit:
            return 0.0
        return max(0.0, self._window_s - (now - self._events[0]))
