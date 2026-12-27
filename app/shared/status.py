from dataclasses import dataclass
from enum import StrEnum

MAX_FAULT_MESSAGE_LENGTH = 200


class ReportedStatus(StrEnum):
    """What a sensor says about itself in a heartbeat."""

    OK = "OK"
    FAULT = "FAULT"


class FaultCode(StrEnum):
    NO_IMAGE = "NO_IMAGE"
    LENS_BLOCKED = "LENS_BLOCKED"
    HARDWARE_FAILURE = "HARDWARE_FAILURE"
    OVERHEATING = "OVERHEATING"
    LOW_POWER = "LOW_POWER"
    INVALID_READING = "INVALID_READING"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class Fault:
    code: FaultCode
    message: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "message", _clean(self.message))


def resolve_fault(
    status: ReportedStatus, code: str | None, message: str | None
) -> Fault | None:
    """Turn what a sensor reported into a fault, or None if it is fine.

    Contradictory or unrecognised reports count as faults: losing a real one
    is worse than raising a false one.
    """
    raw_code = (code or "").strip()
    message = message or ""
    if ReportedStatus(status) is ReportedStatus.OK and not raw_code:
        return None
    if not raw_code:
        return Fault(FaultCode.UNKNOWN, message)
    try:
        return Fault(FaultCode(raw_code.upper()), message)
    except ValueError:
        details = f"{raw_code}: {message}" if message else raw_code
        return Fault(FaultCode.UNKNOWN, details)


def _clean(text: str) -> str:
    """Drop control characters and limit length; the text will be displayed."""
    text = text[: MAX_FAULT_MESSAGE_LENGTH * 10]  # Bounds the work below.
    printable = "".join(c for c in text if c.isprintable() or c.isspace())
    return " ".join(printable.split())[:MAX_FAULT_MESSAGE_LENGTH]
