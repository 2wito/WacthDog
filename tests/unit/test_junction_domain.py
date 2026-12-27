import pytest

from app.modules.junction.domain import (
    JunctionController,
    JunctionPolicy,
    Mode,
    Reason,
    SensorView,
)

TOTAL = 10


def make_policy(**overrides):
    values = {
        "emergency_unhealthy_ratio": 0.5,
        "recovery_healthy_ratio": 0.7,
        "recovery_hold_s": 60.0,
        "max_evaluation_gap_s": 3.0,
    }
    return JunctionPolicy(**(values | overrides))


def sensors(unhealthy=0, critical_ok=True):
    """Ten sensors: `critical` plus nine regular ones, `s1` to `s9`."""
    regular = [
        SensorView(f"s{i}", is_critical=False, healthy=i > unhealthy)
        for i in range(1, TOTAL)
    ]
    return [SensorView("critical", is_critical=True, healthy=critical_ok), *regular]


class Junction:
    """Evaluates once per second, like the real watchdog loop."""

    def __init__(self):
        self.controller = JunctionController(make_policy())
        self.now = 0.0

    def run(self, seconds, view):
        for _ in range(seconds):
            decision = self.evaluate(view)
            self.now += 1
        return decision

    def evaluate(self, view):
        return self.controller.evaluate(view, self.now)


@pytest.fixture
def junction():
    return Junction()


@pytest.fixture
def smart(junction):
    assert junction.run(61, sensors()).mode is Mode.SMART
    return junction


def test_starts_in_fixed_time_even_when_everything_is_healthy(junction):
    decision = junction.evaluate(sensors())

    assert decision.mode is Mode.FIXED_TIME
    assert decision.reason is Reason.STARTUP
    assert decision.unhealthy_sensor_ids == ()


def test_becomes_smart_after_exactly_the_hold_time(junction):
    junction.run(60, sensors())

    assert junction.controller.evaluate(sensors(), 59.9).mode is Mode.FIXED_TIME
    decision = junction.controller.evaluate(sensors(), 60.0)
    assert decision.mode is Mode.SMART
    assert decision.reason is Reason.HEALTHY


def test_no_sensors_is_an_emergency(junction, smart):
    decision = smart.evaluate([])

    assert decision.mode is Mode.FIXED_TIME
    assert decision.reason is Reason.NO_SENSORS


def test_no_sensors_never_becomes_smart(junction):
    assert junction.run(200, []).mode is Mode.FIXED_TIME


def test_three_regular_failures_stay_smart(smart):
    decision = smart.run(100, sensors(unhealthy=3))

    assert decision.mode is Mode.SMART
    assert decision.unhealthy_sensor_ids == ("s1", "s2", "s3")


def test_one_critical_failure_is_an_immediate_emergency(smart):
    decision = smart.evaluate(sensors(critical_ok=False))

    assert decision.mode is Mode.FIXED_TIME
    assert decision.reason is Reason.CRITICAL_SENSOR_UNHEALTHY
    assert decision.unhealthy_sensor_ids == ("critical",)


@pytest.mark.parametrize(
    ("unhealthy", "mode"), [(4, Mode.SMART), (5, Mode.FIXED_TIME), (9, Mode.FIXED_TIME)]
)
def test_half_or_more_unhealthy_is_an_emergency(smart, unhealthy, mode):
    assert smart.evaluate(sensors(unhealthy=unhealthy)).mode is mode


def test_majority_reason(smart):
    assert smart.evaluate(sensors(unhealthy=5)).reason is Reason.MAJORITY_UNHEALTHY


def test_critical_reason_wins_over_majority(smart):
    decision = smart.evaluate(sensors(unhealthy=9, critical_ok=False))

    assert decision.reason is Reason.CRITICAL_SENSOR_UNHEALTHY


def test_recovery_takes_the_full_hold_time(smart):
    smart.run(1, sensors(unhealthy=5))

    waiting = smart.run(60, sensors(unhealthy=3))
    assert waiting.mode is Mode.FIXED_TIME
    assert waiting.reason is Reason.RECOVERING
    assert smart.evaluate(sensors(unhealthy=3)).mode is Mode.SMART


@pytest.mark.parametrize(
    "interruption", [sensors(unhealthy=4), sensors(critical_ok=False), []]
)
def test_any_interruption_restarts_the_hold(smart, interruption):
    smart.run(1, sensors(unhealthy=5))
    smart.run(50, sensors())
    smart.run(1, interruption)

    assert smart.run(60, sensors()).mode is Mode.FIXED_TIME
    assert smart.evaluate(sensors()).mode is Mode.SMART


def test_sixty_percent_healthy_keeps_the_current_mode(smart):
    assert smart.run(100, sensors(unhealthy=4)).mode is Mode.SMART

    smart.run(1, sensors(unhealthy=5))
    assert smart.run(100, sensors(unhealthy=4)).mode is Mode.FIXED_TIME


def test_unhealthy_critical_sensor_blocks_recovery(junction):
    decision = junction.run(200, sensors(critical_ok=False))

    assert decision.mode is Mode.FIXED_TIME


def test_junction_does_not_flap_with_its_sensors(smart):
    modes = [
        smart.run(1, sensors(critical_ok=second % 10 != 0)).mode
        for second in range(300)
    ]

    assert set(modes) == {Mode.FIXED_TIME}


def test_time_without_evaluations_does_not_count_towards_recovery(junction):
    junction.run(1, sensors())
    junction.now = 60.0

    assert junction.evaluate(sensors()).mode is Mode.FIXED_TIME
    junction.run(60, sensors())
    assert junction.evaluate(sensors()).mode is Mode.SMART


def test_smart_does_not_survive_a_stalled_loop(smart):
    smart.now += 10

    decision = smart.evaluate(sensors())

    assert decision.mode is Mode.FIXED_TIME
    assert decision.reason is Reason.RECOVERING


def test_gap_of_exactly_the_allowed_length_is_fine(junction):
    controller = junction.controller
    for now in range(0, 61, 3):
        decision = controller.evaluate(sensors(), now)

    assert decision.mode is Mode.SMART


@pytest.mark.parametrize("now", [float("nan"), float("inf")])
def test_invalid_time_is_rejected(smart, now):
    with pytest.raises(ValueError):
        smart.controller.evaluate(sensors(), now)


@pytest.mark.parametrize(
    "overrides",
    [
        {"emergency_unhealthy_ratio": 0},
        {"emergency_unhealthy_ratio": 1.1},
        {"recovery_healthy_ratio": float("nan")},
        {"recovery_healthy_ratio": 0.5},
        {"recovery_hold_s": 0},
        {"max_evaluation_gap_s": -1},
    ],
)
def test_unsafe_policy_is_rejected(overrides):
    with pytest.raises(ValueError):
        make_policy(**overrides)


@pytest.mark.parametrize("threshold_tenths", range(6, 11))
@pytest.mark.parametrize("total", [10, 20, 30, 50, 70, 90])
def test_exact_recovery_threshold_is_enough(threshold_tenths, total):
    healthy_count = total * threshold_tenths // 10
    policy = make_policy(recovery_healthy_ratio=threshold_tenths / 10)
    controller = JunctionController(policy)
    view = [SensorView(str(i), False, healthy=i < healthy_count) for i in range(total)]

    for now in range(61):
        decision = controller.evaluate(view, now)

    assert decision.mode is Mode.SMART
