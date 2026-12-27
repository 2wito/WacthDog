import pytest

from app.shared.sliding_window import SlidingWindow


def window_with(*times, limit=3, window_s=10.0):
    window = SlidingWindow(window_s=window_s, limit=limit)
    for time in times:
        window.add(time)
    return window


def test_full_only_when_the_limit_is_reached():
    assert not window_with(0, 1).is_full(1)
    assert window_with(0, 1, 2).is_full(2)


def test_window_slides_instead_of_resetting():
    window = window_with(0, 8, 9)

    assert window.is_full(9.9)
    assert not window.is_full(10)
    window.add(11)
    # 8, 9 and 11 cross the point where a fixed 10 second bucket would reset.
    assert window.is_full(11)


def test_seconds_until_free():
    window = window_with(0, 1, 2)

    assert window.seconds_until_free(4) == 6
    assert window.seconds_until_free(10) == 0
    assert window_with(0).seconds_until_free(0) == 0


def test_out_of_order_events_are_clamped():
    window = window_with(5, 6, 4)

    assert window.is_full(14.9)
    assert not window.is_full(15)


def test_invalid_time_is_rejected():
    with pytest.raises(ValueError):
        window_with(float("nan"))


@pytest.mark.parametrize("arguments", [{"limit": 0}, {"window_s": 0}])
def test_invalid_configuration_is_rejected(arguments):
    with pytest.raises(ValueError):
        window_with(**arguments)
