from datetime import datetime, timedelta


class FakeClock:
    """A clock that moves only when a test tells it to."""

    def __init__(self, start: datetime) -> None:
        self._wall = start
        self._monotonic = 1000.0

    def monotonic(self) -> float:
        return self._monotonic

    def utc_now(self) -> datetime:
        return self._wall

    def advance(self, seconds: float) -> None:
        """Let real time pass: both clocks move."""
        self._monotonic += seconds
        self._wall += timedelta(seconds=seconds)

    def jump_wall(self, seconds: float) -> None:
        """Change the system time without any real time passing."""
        self._wall += timedelta(seconds=seconds)
