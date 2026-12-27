import pytest

from app.modules.telemetry.rate_limit import HeartbeatRateLimiter


@pytest.fixture
def limiter():
    return HeartbeatRateLimiter(limit=3, window_s=1.0)


def test_heartbeats_above_the_limit_must_wait(limiter):
    assert [limiter.try_acquire("cam-1", 0) for _ in range(3)] == [0, 0, 0]

    assert limiter.try_acquire("cam-1", 0.25) == 0.75


def test_sensors_do_not_share_a_limit(limiter):
    for _ in range(4):
        limiter.try_acquire("noisy", 0)

    assert limiter.try_acquire("quiet", 0) == 0


def test_flooding_sensor_is_still_heard_every_window(limiter):
    accepted = [
        step / 8 for step in range(80) if limiter.try_acquire("cam-1", step / 8) == 0
    ]

    gaps = [later - earlier for earlier, later in zip(accepted, accepted[1:])]
    assert max(gaps) <= 1.0
    # Three per second. Rejected attempts do not extend the wait.
    assert len(accepted) == 30


def test_forgotten_sensor_starts_fresh(limiter):
    for _ in range(3):
        limiter.try_acquire("cam-1", 0)
    limiter.forget("cam-1")
    limiter.forget("never-seen")

    assert limiter.try_acquire("cam-1", 0) == 0
