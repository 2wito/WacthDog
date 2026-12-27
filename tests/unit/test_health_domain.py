import pytest

from app.modules.health.domain import HealthPolicy, SensorHealth, SensorState
from app.shared.status import ReportedStatus

OK = ReportedStatus.OK
FAULT = ReportedStatus.FAULT


@pytest.fixture
def sensor():
    return SensorHealth(
        HealthPolicy(stale_after_s=5.0, flap_window_s=60.0, flap_transitions=4)
    )


def beat(sensor, *times, status=OK):
    for now in times:
        sensor.record_heartbeat(now, status)


def test_sensor_that_never_reported_is_unknown(sensor):
    assert sensor.evaluate(0) is SensorState.UNKNOWN
    assert sensor.evaluate(1000) is SensorState.UNKNOWN


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (0, SensorState.ONLINE),
        (5.0, SensorState.ONLINE),
        (5.1, SensorState.STALE),
        (1000, SensorState.STALE),
    ],
)
def test_silence_makes_a_sensor_stale(sensor, now, expected):
    beat(sensor, 0)

    assert sensor.evaluate(now) is expected


def test_sensor_recovers_after_a_single_disconnect(sensor):
    beat(sensor, 0)
    assert sensor.evaluate(6) is SensorState.STALE
    beat(sensor, 10)

    assert sensor.evaluate(10) is SensorState.ONLINE


def test_steady_heartbeats_never_count_as_flapping(sensor):
    for now in range(0, 300, 5):
        beat(sensor, now)
        assert sensor.evaluate(now) is SensorState.ONLINE


def test_two_gaps_within_the_window_are_flapping(sensor):
    # Disconnected at 5 and 15, reconnected at 10 and 20.
    beat(sensor, 0, 10, 20)

    assert sensor.evaluate(20) is SensorState.FLAPPING


def test_three_transitions_are_not_flapping(sensor):
    beat(sensor, 0, 10)

    assert sensor.evaluate(16) is SensorState.STALE


def test_evaluations_during_a_gap_do_not_change_the_count(sensor):
    beat(sensor, 0)
    for now in range(1, 10):
        sensor.evaluate(now)
    beat(sensor, 10)
    assert sensor.evaluate(10) is SensorState.ONLINE

    for now in range(11, 20):
        assert sensor.evaluate(now) is not SensorState.FLAPPING
    beat(sensor, 20)
    assert sensor.evaluate(20) is SensorState.FLAPPING


def test_flapping_ends_when_transitions_leave_the_window(sensor):
    beat(sensor, 0, 10, 20)
    beat(sensor, *range(25, 70, 5))

    # The oldest of the four transitions happened at 5.
    assert sensor.evaluate(64.9) is SensorState.FLAPPING
    assert sensor.evaluate(65) is SensorState.ONLINE


def test_flapping_sensor_that_goes_silent_becomes_stale(sensor):
    beat(sensor, 0, 10, 20)

    # A fifth transition, the disconnect at 25, leaves 10 as the oldest.
    assert sensor.evaluate(30) is SensorState.FLAPPING
    assert sensor.evaluate(70.1) is SensorState.STALE


def test_gaps_far_apart_are_not_flapping(sensor):
    beat(sensor, 0, 10)
    beat(sensor, *range(15, 101, 5))
    beat(sensor, 110)

    assert sensor.evaluate(110) is SensorState.ONLINE


def test_reported_fault_is_faulty_even_though_heartbeats_arrive(sensor):
    beat(sensor, 0, status=FAULT)

    assert sensor.evaluate(5.0) is SensorState.FAULTY


def test_old_fault_report_becomes_stale(sensor):
    beat(sensor, 0, status=FAULT)

    assert sensor.evaluate(5.1) is SensorState.STALE


def test_ok_heartbeat_clears_a_fault(sensor):
    beat(sensor, 0, status=FAULT)
    beat(sensor, 1)

    assert sensor.evaluate(1) is SensorState.ONLINE


def test_fault_takes_priority_over_flapping(sensor):
    beat(sensor, 0, 10)
    beat(sensor, 20, status=FAULT)

    assert sensor.evaluate(20) is SensorState.FAULTY


def test_switching_between_ok_and_fault_is_not_flapping(sensor):
    for now in range(10):
        beat(sensor, now, status=FAULT if now % 2 else OK)
    beat(sensor, 10)

    assert sensor.evaluate(10) is SensorState.ONLINE


@pytest.mark.parametrize("state", list(SensorState))
def test_only_online_is_healthy(state):
    assert state.is_healthy is (state is SensorState.ONLINE)
