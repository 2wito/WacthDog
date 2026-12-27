import pytest
from pydantic import ValidationError

from app.config import Settings
from tests.fakes import ADMIN_KEY, SENSOR_KEY, make_settings


def test_defaults_match_the_design():
    settings = make_settings()

    assert settings.evaluation_interval_s == 1.0
    assert settings.stale_after_s == 5.0
    assert settings.flap_window_s == 60.0
    assert settings.flap_transitions == 4
    assert settings.emergency_unhealthy_ratio == 0.5
    assert settings.recovery_healthy_ratio == 0.7
    assert settings.recovery_hold_s == 60.0
    assert settings.decision_valid_for_s == 3.0
    assert settings.clock_jump_threshold_s == 2.0
    assert settings.heartbeat_retention_days == 7
    assert settings.fault_clear_after_s == 60.0
    assert settings.rate_limit_heartbeats == 10
    assert settings.rate_limit_window_s == 1.0


def test_environment_variable_overrides_default(monkeypatch):
    monkeypatch.setenv("WATCHDOG_STALE_AFTER_S", "12.5")

    assert make_settings().stale_after_s == 12.5


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("evaluation_interval_s", 0),
        ("stale_after_s", -1),
        ("stale_after_s", float("inf")),
        ("recovery_hold_s", float("nan")),
        ("flap_transitions", 0),
        ("emergency_unhealthy_ratio", 0),
        ("emergency_unhealthy_ratio", 1.1),
        ("recovery_healthy_ratio", 0),
        ("recovery_healthy_ratio", 1.1),
        ("heartbeat_retention_days", 0),
    ],
)
def test_unsafe_values_are_rejected(field, value):
    with pytest.raises(ValidationError):
        make_settings(**{field: value})


def test_decision_must_stay_valid_longer_than_one_evaluation():
    with pytest.raises(ValidationError):
        make_settings(evaluation_interval_s=3, decision_valid_for_s=3)


def test_recovery_cannot_overlap_with_an_emergency():
    # 40% healthy would mean "recover" and "emergency" at the same time.
    with pytest.raises(ValidationError):
        make_settings(emergency_unhealthy_ratio=0.5, recovery_healthy_ratio=0.4)


def test_rate_limit_cannot_make_a_sensor_stale():
    with pytest.raises(ValidationError):
        make_settings(stale_after_s=5, rate_limit_window_s=5)


@pytest.mark.parametrize("name", ["admin_api_key", "sensor_api_key"])
@pytest.mark.parametrize("key", ["", "short", "a" * 31, "k" * 40 + "\n", "מפתח" * 10])
def test_weak_api_keys_are_rejected_without_being_printed(name, key):
    with pytest.raises(ValidationError) as error:
        make_settings(**{name: key})

    if key:
        assert key not in str(error.value)


def test_api_keys_are_required():
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_the_two_keys_must_differ():
    with pytest.raises(ValidationError):
        make_settings(sensor_api_key=ADMIN_KEY)


def test_keys_do_not_appear_when_settings_are_printed():
    text = repr(make_settings())

    assert ADMIN_KEY not in text
    assert SENSOR_KEY not in text
