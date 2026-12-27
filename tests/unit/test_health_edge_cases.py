import pytest

from app.modules.health.domain import HealthPolicy, SensorHealth, SensorState
from app.shared.status import ReportedStatus

OK = ReportedStatus.OK
FAULT = ReportedStatus.FAULT
NOT_FINITE = [float("nan"), float("inf"), float("-inf")]


def make_policy(**overrides):
    values = {"stale_after_s": 5.0, "flap_window_s": 60.0, "flap_transitions": 4}
    return HealthPolicy(**(values | overrides))


@pytest.fixture
def sensor():
    return SensorHealth(make_policy())


@pytest.mark.parametrize("now", NOT_FINITE)
def test_invalid_time_never_yields_a_state(sensor, now):
    sensor.record_heartbeat(0, OK)

    with pytest.raises(ValueError):
        sensor.evaluate(now)


@pytest.mark.parametrize("now", NOT_FINITE)
def test_heartbeat_with_invalid_time_changes_nothing(sensor, now):
    with pytest.raises(ValueError):
        sensor.record_heartbeat(now, OK)

    assert sensor.evaluate(0) is SensorState.UNKNOWN


def test_plain_string_status_is_understood(sensor):
    sensor.record_heartbeat(0, "FAULT")

    assert sensor.evaluate(0) is SensorState.FAULTY


@pytest.mark.parametrize("status", ["BROKEN", "", None])
def test_unknown_status_is_rejected_and_changes_nothing(sensor, status):
    with pytest.raises(ValueError):
        sensor.record_heartbeat(0, status)

    assert sensor.evaluate(0) is SensorState.UNKNOWN


def test_heartbeat_overtaken_by_a_newer_one_is_ignored(sensor):
    assert sensor.record_heartbeat(10, FAULT) is True
    assert sensor.record_heartbeat(9, OK) is False

    assert sensor.evaluate(10) is SensorState.FAULTY
    assert sensor.evaluate(15) is SensorState.FAULTY


def test_heartbeat_processed_after_a_later_evaluation_still_counts(sensor):
    sensor.record_heartbeat(0, OK)
    assert sensor.evaluate(6) is SensorState.STALE

    # Received at 4, but the evaluation at 6 ran first.
    sensor.record_heartbeat(4, OK)

    assert sensor.evaluate(6) is SensorState.ONLINE
    assert sensor.evaluate(9.1) is SensorState.STALE


def test_evaluation_slightly_older_than_the_heartbeat_is_online(sensor):
    sensor.record_heartbeat(10, OK)

    assert sensor.evaluate(9.99) is SensorState.ONLINE


@pytest.mark.parametrize(
    "overrides",
    [
        {"stale_after_s": 0},
        {"stale_after_s": float("nan")},
        {"flap_window_s": float("inf")},
        {"flap_window_s": -1},
        {"flap_transitions": 0},
        # Four transitions always span at least one stale period.
        {"flap_window_s": 5.0},
    ],
)
def test_policy_that_cannot_work_is_rejected(overrides):
    with pytest.raises(ValueError):
        make_policy(**overrides)
