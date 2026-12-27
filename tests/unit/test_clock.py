from datetime import UTC, datetime, timedelta

import pytest

from app.shared.clock import TrustedClock
from app.shared.system_clock import SystemClock
from tests.fakes import FakeClock

START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def source():
    return FakeClock(START)


@pytest.fixture
def clock(source):
    return TrustedClock(source, jump_threshold_s=2.0)


def test_time_passes_normally(source, clock):
    before = clock.monotonic()
    source.advance(10)

    assert clock.monotonic() - before == 10
    assert clock.utc_now() == START + timedelta(seconds=10)
    assert clock.check() is None


@pytest.mark.parametrize("jump", [3600, -3600])
def test_wall_jump_does_not_affect_trusted_time(source, clock, jump):
    before = clock.monotonic()
    source.advance(5)
    source.jump_wall(jump)

    # Correct before the jump is even checked, and still correct after it.
    assert clock.utc_now() == START + timedelta(seconds=5)
    clock.check()
    source.advance(5)
    assert clock.utc_now() == START + timedelta(seconds=10)
    assert clock.monotonic() - before == 10


@pytest.mark.parametrize("jump", [3600, -3600])
def test_jump_is_reported_once(source, clock, jump):
    source.advance(5)
    source.jump_wall(jump)

    anomaly = clock.check()

    assert anomaly is not None
    assert anomaly.jump_seconds == jump
    assert anomaly.detected_at == START + timedelta(seconds=5)
    source.advance(1)
    assert clock.check() is None


def test_jump_back_to_correct_time_is_a_second_anomaly(source, clock):
    source.jump_wall(3600)
    clock.check()
    source.jump_wall(-3600)

    anomaly = clock.check()

    assert anomaly is not None
    assert anomaly.jump_seconds == -3600
    assert clock.utc_now() == START


def test_correction_at_threshold_is_adopted(source, clock):
    source.jump_wall(2.0)

    assert clock.check() is None
    assert clock.utc_now() == START + timedelta(seconds=2)


@pytest.mark.parametrize("jump", [2.1, -2.1])
def test_change_above_threshold_is_rejected(source, clock, jump):
    source.jump_wall(jump)

    assert clock.check() is not None
    assert clock.utc_now() == START


def test_small_corrections_are_still_adopted_after_a_rejected_jump(source, clock):
    source.jump_wall(3600)
    clock.check()
    source.jump_wall(1)

    assert clock.check() is None
    assert clock.utc_now() == START + timedelta(seconds=1)


def test_utc_never_goes_backwards_after_negative_correction(source, clock):
    source.advance(10)
    last = clock.utc_now()
    source.jump_wall(-1)
    clock.check()

    assert clock.utc_now() == last
    source.advance(0.5)
    assert clock.utc_now() == last
    source.advance(1.5)
    assert clock.utc_now() == last + timedelta(seconds=1)


def test_start_earlier_than_last_record_is_reported(clock):
    anomaly = clock.check_against(START + timedelta(hours=1))

    assert anomaly is not None
    assert anomaly.jump_seconds == -3600
    assert anomaly.detected_at == START


@pytest.mark.parametrize("last", [None, START, START - timedelta(days=1)])
def test_plausible_start_time_is_not_reported(clock, last):
    assert clock.check_against(last) is None


def test_system_clock_is_utc_and_monotonic():
    system = SystemClock()

    assert system.utc_now().utcoffset() == timedelta(0)
    first = system.monotonic()
    assert system.monotonic() >= first


def test_naive_source_time_is_rejected():
    with pytest.raises(ValueError):
        TrustedClock(FakeClock(datetime(2026, 1, 1)), jump_threshold_s=2.0)
