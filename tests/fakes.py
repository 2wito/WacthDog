from datetime import datetime, timedelta

from app.config import Settings
from app.shared.errors import StorageUnavailable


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


class FakeStorage:
    """In-memory stand-in for every repository. Set `fail` to simulate an outage."""

    def __init__(self) -> None:
        self.rows: list = []
        self.fail = False

    def _check(self) -> None:
        if self.fail:
            raise StorageUnavailable("simulated outage")

    def add(self, row) -> None:
        self._check()
        self.rows.append(row)


class FakeEvents:
    """Remembers (type, sensor id, details) of every recorded event."""

    def __init__(self) -> None:
        self.recorded: list = []

    def record(self, type, sensor_id=None, /, **details) -> None:
        self.recorded.append((type, sensor_id, details))

    def types(self) -> list[str]:
        return [type for type, _, _ in self.recorded]


class FakeSensorRepository(FakeStorage):
    def update(self, sensor) -> None:
        self._check()
        self.rows = [sensor if row.id == sensor.id else row for row in self.rows]

    def remove(self, sensor_id: str) -> None:
        self._check()
        self.rows = [row for row in self.rows if row.id != sensor_id]

    def list_all(self) -> list:
        self._check()
        return list(self.rows)


class FakeAlertRepository(FakeStorage):
    def save(self, alert) -> None:
        self._check()
        self.rows = [row for row in self.rows if row.id != alert.id] + [alert]

    def list_open(self) -> list:
        self._check()
        return [row for row in self.rows if row.resolved_at is None]


class FakeDecisionRepository(FakeStorage):
    def list_recent(self, limit: int) -> list:
        self._check()
        return self.rows[::-1][:limit]


ADMIN_KEY = "test-admin-key-0123456789-abcdefgh"
SENSOR_KEY = "test-sensor-key-0123456789-abcdefg"


def make_settings(**overrides) -> Settings:
    """Settings that ignore the developer's own .env file."""
    keys = {"admin_api_key": ADMIN_KEY, "sensor_api_key": SENSOR_KEY}
    return Settings(_env_file=None, **(keys | overrides))
