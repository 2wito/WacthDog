import random

import pytest
from mock_stream import SENSORS, JunctionStream, MockSensor, SensorStream

from app.modules.telemetry.adapters.api import HeartbeatBody, SensorBody
from app.shared.status import FaultCode

STALE_AFTER_S = 5


def longest_silence(reports):
    longest = current = 0
    for report in reports:
        current = 0 if report else current + 1
        longest = max(longest, current)
    return longest


def quiet_stream(sensor: MockSensor) -> SensorStream:
    stream = SensorStream(sensor, random.Random(1), silence_s=STALE_AFTER_S + 2)
    stream._average_gap = float("inf")  # No failures except the one under test.
    return stream


def test_sensors_are_valid_and_unique():
    for sensor in SENSORS:
        SensorBody(id=sensor.id, type=sensor.kind.label, is_critical=sensor.is_critical)
        assert set(sensor.kind.faults) <= set(FaultCode)
    assert len({sensor.id for sensor in SENSORS}) == len(SENSORS) == 16
    assert sum(sensor.is_critical for sensor in SENSORS) == 2


def test_an_hour_of_data_is_valid_and_varied():
    junction = JunctionStream(random.Random(7), STALE_AFTER_S)
    seconds = [junction.next_reports() for _ in range(3600)]

    bodies = [HeartbeatBody(**r) for second in seconds for r in second.values()]
    assert {body.status for body in bodies} == {"OK", "FAULT"}
    for sensor in SENSORS:
        reports = [second.get(sensor.id) for second in seconds]
        assert longest_silence(reports) > STALE_AFTER_S
        assert sum(report is not None for report in reports) > 1800


def test_same_seed_repeats_the_run():
    first, second = (JunctionStream(random.Random(3), 5) for _ in range(2))

    assert [first.next_reports() for _ in range(300)] == [
        second.next_reports() for _ in range(300)
    ]


@pytest.mark.parametrize("failure", ["silent", "loose cable"])
def test_failure_is_long_enough_to_be_noticed_and_ends(failure):
    stream = quiet_stream(SENSORS[0])
    stream.start_failure(failure)
    reports = [stream.next_report() for _ in range(60)]

    assert longest_silence(reports) > STALE_AFTER_S
    assert all(report["status"] == "OK" for report in reports[-10:])


def test_outage_silences_a_majority_but_no_critical_sensor():
    junction = JunctionStream(random.Random(1), STALE_AFTER_S)
    junction.start_outage()
    sending = junction.next_reports()

    assert len(sending) < len(SENSORS) / 2
    assert {"cam-north", "cam-south"} <= set(sending)
