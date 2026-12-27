from datetime import UTC, datetime, timedelta

import pytest

from app.modules.alerts.domain import AlertBook, AlertNotFound
from app.shared.status import Fault, FaultCode, ReportedStatus, resolve_fault

START = datetime(2026, 1, 1, tzinfo=UTC)
NO_IMAGE = Fault(FaultCode.NO_IMAGE, "black frame")
OVERHEATING = Fault(FaultCode.OVERHEATING)


def at(seconds):
    return START + timedelta(seconds=seconds)


@pytest.fixture
def book():
    return AlertBook(clear_after_s=60.0)


def observe(book, fault, now, sensor_id="cam-1"):
    return book.observe(sensor_id, fault, now=now, at=at(now))


def test_fault_raises_one_alert_that_needs_attention(book):
    [alert] = observe(book, NO_IMAGE, 0)

    assert alert.sensor_id == "cam-1"
    assert alert.fault == NO_IMAGE
    assert alert.raised_at == START
    assert alert.needs_attention
    assert observe(book, NO_IMAGE, 1) == []
    assert book.open_alerts() == [alert]


def test_healthy_heartbeats_raise_nothing(book):
    assert observe(book, None, 0) == []
    assert book.open_alerts() == []


def test_acknowledge_silences_the_alert_but_keeps_it_open(book):
    [alert] = observe(book, NO_IMAGE, 0)

    acknowledged = book.acknowledge(alert.id, at(5))

    assert acknowledged.acknowledged_at == at(5)
    assert not acknowledged.needs_attention
    assert observe(book, NO_IMAGE, 6) == []
    assert book.open_alerts() == [acknowledged]


def test_acknowledging_twice_keeps_the_first_time(book):
    [alert] = observe(book, NO_IMAGE, 0)
    book.acknowledge(alert.id, at(5))

    assert book.acknowledge(alert.id, at(9)).acknowledged_at == at(5)


def test_unknown_alert_cannot_be_acknowledged(book):
    with pytest.raises(AlertNotFound):
        book.acknowledge("missing", START)


def test_a_different_fault_alerts_even_if_the_first_was_acknowledged(book):
    [first] = observe(book, NO_IMAGE, 0)
    book.acknowledge(first.id, at(1))

    [second] = observe(book, OVERHEATING, 2)

    assert second.needs_attention
    assert len(book.open_alerts()) == 2


def test_alert_resolves_only_after_staying_clear(book):
    [alert] = observe(book, NO_IMAGE, 0)
    observe(book, None, 10)

    assert observe(book, None, 69.9) == []
    [resolved] = observe(book, None, 70)

    assert resolved.id == alert.id
    assert resolved.resolved_at == at(70)
    assert not resolved.needs_attention
    assert book.open_alerts() == []


def test_intermittent_fault_does_not_undo_the_acknowledgement(book):
    [alert] = observe(book, NO_IMAGE, 0)
    book.acknowledge(alert.id, at(1))

    for now in range(2, 200):
        assert observe(book, NO_IMAGE if now % 2 else None, now) == []


def test_fault_that_returns_after_resolving_alerts_again(book):
    [first] = observe(book, NO_IMAGE, 0)
    book.acknowledge(first.id, at(1))
    observe(book, None, 2)
    observe(book, None, 62)

    [second] = observe(book, NO_IMAGE, 63)

    assert second.id != first.id
    assert second.needs_attention


def test_removing_a_sensor_resolves_only_its_alerts(book):
    observe(book, NO_IMAGE, 0)
    [other] = observe(book, NO_IMAGE, 0, sensor_id="cam-2")

    [resolved] = book.forget("cam-1", at(5))

    assert resolved.sensor_id == "cam-1"
    assert resolved.resolved_at == at(5)
    assert book.open_alerts() == [other]


def test_restored_alert_keeps_its_acknowledgement(book):
    [alert] = observe(book, NO_IMAGE, 0)
    acknowledged = book.acknowledge(alert.id, at(1))

    restored = AlertBook(clear_after_s=60.0, open_alerts=[acknowledged])

    assert observe(restored, NO_IMAGE, 2) == []
    assert restored.open_alerts() == [acknowledged]


def test_fault_without_details_still_counts():
    fault = resolve_fault(ReportedStatus.FAULT, None, None)

    assert fault == Fault(FaultCode.UNKNOWN)


def test_unrecognised_code_is_kept_instead_of_dropping_the_fault():
    fault = resolve_fault(ReportedStatus.FAULT, "E-1234", "from new firmware")

    assert fault is not None
    assert fault.code is FaultCode.UNKNOWN
    assert fault.message == "E-1234: from new firmware"


def test_ok_status_with_a_fault_code_is_treated_as_a_fault():
    fault = resolve_fault(ReportedStatus.OK, "NO_IMAGE", None)

    assert fault == Fault(FaultCode.NO_IMAGE)


def test_ok_status_without_a_code_is_not_a_fault():
    assert resolve_fault(ReportedStatus.OK, None, "all good") is None
    assert resolve_fault(ReportedStatus.OK, "", None) is None


def test_fault_message_is_cleaned_and_shortened():
    fault = Fault(FaultCode.UNKNOWN, "a\n\x1b[31mb\u202e" + "x" * 500)

    assert fault.message.startswith("a [31mb")
    assert fault.message.isprintable()
    assert len(fault.message) == 200
