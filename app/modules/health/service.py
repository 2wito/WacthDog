from app.modules.health.domain import (
    HealthPolicy,
    SensorHealth,
    SensorState,
    StateChange,
)
from app.modules.health.ports import TransitionRepository
from app.shared.clock import Clock
from app.shared.events import EventRecorder, EventType
from app.shared.history_writer import HistoryWriter
from app.shared.status import ReportedStatus


class HealthService:
    def __init__(
        self,
        policy: HealthPolicy,
        clock: Clock,
        transitions: TransitionRepository,
        writer: HistoryWriter,
        events: EventRecorder,
    ) -> None:
        self._policy = policy
        self._clock = clock
        self._transitions = transitions
        self._writer = writer
        self._events = events
        self._sensors: dict[str, SensorHealth] = {}
        self._states: dict[str, SensorState] = {}

    def use_policy(self, policy: HealthPolicy) -> None:
        self._policy = policy
        for sensor in self._sensors.values():
            sensor.use_policy(policy)

    def track(self, sensor_id: str) -> None:
        self._sensors[sensor_id] = SensorHealth(self._policy)
        self._states[sensor_id] = SensorState.UNKNOWN

    def untrack(self, sensor_id: str) -> None:
        self._sensors.pop(sensor_id, None)
        self._states.pop(sensor_id, None)

    def record_heartbeat(
        self, sensor_id: str, status: ReportedStatus, now: float
    ) -> bool:
        return self._sensors[sensor_id].record_heartbeat(now, status)

    def seconds_since_heartbeat(self, sensor_id: str) -> float | None:
        """None if the sensor has not sent anything since the server started."""
        now = self._clock.monotonic()
        return self._sensors[sensor_id].seconds_since_heartbeat(now)

    def evaluate(self) -> dict[str, SensorState]:
        """Return the current state of every sensor and record what changed."""
        now = self._clock.monotonic()
        for sensor_id, sensor in self._sensors.items():
            state = sensor.evaluate(now)
            previous = self._states[sensor_id]
            if state is not previous:
                self._states[sensor_id] = state
                change = StateChange(sensor_id, previous, state, self._clock.utc_now())
                self._writer.submit(self._transitions.add, change)
                self._events.record(
                    EventType.SENSOR_STATE_CHANGED,
                    sensor_id,
                    previous=previous,
                    state=state,
                )
        return dict(self._states)
