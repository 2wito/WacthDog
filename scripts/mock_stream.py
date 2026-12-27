"""Streams random data from sixteen fake sensors until stopped with Ctrl-C.

    python scripts/mock_stream.py

Sensors fail and recover by themselves, so the monitoring page has something to
show. Reads the same settings as the server, and removes its sensors at the end.
"""

import argparse
import random
import sys
import time
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError

from pydantic import ValidationError
from simulator import Api, local_url, register_all, remove_all

from app.config import Settings

# Average seconds between failures.
REGULAR_FAILURE_EVERY_S = 150
CRITICAL_FAILURE_EVERY_S = 400
OUTAGE_EVERY_S = 300
OUTAGE_SHARE = 0.8  # Of the regular sensors, enough to be a majority.

Report = dict[str, Any]


@dataclass(frozen=True)
class Kind:
    """What one type of sensor measures and how it can break."""

    label: str
    metrics: dict[str, tuple[float, float]]
    faults: dict[str, str]


CAMERA = Kind(
    "מצלמה",
    {"fps": (24, 30), "temperature_c": (35, 60)},
    {
        "NO_IMAGE": "התמונה שחורה",
        "LENS_BLOCKED": "לכלוך על העדשה",
        "OVERHEATING": "המצלמה התחממה מדי",
    },
)
RADAR = Kind(
    "מכ״ם",
    {"speed_kmh": (0, 90), "targets": (0, 12)},
    {
        "INVALID_READING": "נמדדה מהירות לא הגיונית",
        "HARDWARE_FAILURE": "האנטנה לא מגיבה",
    },
)
LOOP = Kind(
    "גלאי בכביש",
    {"vehicles_per_min": (0, 40)},
    {"INVALID_READING": "ספירת הרכבים לא הגיונית", "LOW_POWER": "המתח נמוך"},
)
BUTTON = Kind(
    "לחצן הולכי רגל",
    {"presses_per_min": (0, 6)},
    {"HARDWARE_FAILURE": "הלחצן תקוע", "LOW_POWER": "הסוללה חלשה"},
)
WEATHER = Kind(
    "חיישן מזג אוויר",
    {"temperature_c": (5, 38), "humidity_pct": (20, 95)},
    {"INVALID_READING": "נמדדה לחות לא הגיונית"},
)


@dataclass(frozen=True)
class MockSensor:
    id: str
    kind: Kind
    is_critical: bool = False


SENSORS = [
    MockSensor("cam-north", CAMERA, is_critical=True),
    MockSensor("cam-south", CAMERA, is_critical=True),
    MockSensor("cam-east", CAMERA),
    MockSensor("cam-west", CAMERA),
    MockSensor("radar-north", RADAR),
    MockSensor("radar-south", RADAR),
    MockSensor("radar-east", RADAR),
    MockSensor("radar-west", RADAR),
    MockSensor("loop-north", LOOP),
    MockSensor("loop-south", LOOP),
    MockSensor("loop-east", LOOP),
    MockSensor("loop-west", LOOP),
    MockSensor("ped-north", BUTTON),
    MockSensor("ped-south", BUTTON),
    MockSensor("ped-east", BUTTON),
    MockSensor("weather-1", WEATHER),
]


class SensorStream:
    """Decides, second by second, what one sensor sends."""

    def __init__(self, sensor: MockSensor, rng: random.Random, silence_s: int) -> None:
        self.sensor = sensor
        self._rng = rng
        self._silence_s = silence_s  # Long enough for the server to notice.
        self._failure = ""
        self._seconds_left = 0
        self._fault_code = ""
        self._average_gap = (
            CRITICAL_FAILURE_EVERY_S if sensor.is_critical else REGULAR_FAILURE_EVERY_S
        )

    def start_failure(self, failure: str) -> None:
        """`silent`, `loose cable` or `fault`."""
        self._failure = failure
        self._seconds_left = self._silence_s * self._rng.randint(2, 4)
        self._fault_code = self._rng.choice(list(self.sensor.kind.faults))

    def next_report(self) -> Report | None:
        """The next heartbeat, or None to stay silent."""
        self._advance()
        if self._failure == "silent":
            return None
        if self._failure == "loose cable" and self._seconds_left % self._silence_s:
            return None
        if self._failure == "fault":
            message = self.sensor.kind.faults[self._fault_code]
            return self._report("FAULT") | {
                "fault_code": self._fault_code,
                "fault_message": message,
            }
        return self._report("OK")

    def _advance(self) -> None:
        self._seconds_left -= 1
        if self._seconds_left > 0:
            return
        self._failure = ""
        if self._rng.random() < 1 / self._average_gap:
            self.start_failure(self._rng.choice(["silent", "loose cable", "fault"]))

    def _report(self, status: str) -> Report:
        metrics = {
            name: round(self._rng.uniform(low, high), 1)
            for name, (low, high) in self.sensor.kind.metrics.items()
        }
        return {"status": status, "metrics": metrics}


class JunctionStream:
    def __init__(self, rng: random.Random, stale_after_s: float) -> None:
        self._rng = rng
        silence_s = int(stale_after_s) + 2
        self._streams = [SensorStream(s, rng, silence_s) for s in SENSORS]

    def next_reports(self) -> dict[str, Report]:
        if self._rng.random() < 1 / OUTAGE_EVERY_S:
            self.start_outage()
        reports = {s.sensor.id: s.next_report() for s in self._streams}
        return {id_: report for id_, report in reports.items() if report}

    def start_outage(self) -> None:
        """Silence most regular sensors at once, like a failed network switch."""
        regular = [s for s in self._streams if not s.sensor.is_critical]
        for stream in self._rng.sample(regular, round(len(regular) * OUTAGE_SHARE)):
            stream.start_failure("silent")


def send_all(api: Api, reports: dict[str, Report]) -> None:
    for sensor_id, report in reports.items():
        try:
            api.send(sensor_id, report)
        except HTTPError as error:
            # 404: removed on the monitoring page, so leave it removed.
            if error.code not in {404, 429}:
                raise


def stream(api: Api, junction: JunctionStream, seconds: float) -> None:
    """Send once per second. A restarting server is waited for."""
    started = time.monotonic()
    is_connected = True
    while time.monotonic() - started < seconds:
        try:
            send_all(api, junction.next_reports())
            if not is_connected:
                print("Connected again", flush=True)
            is_connected = True
        except HTTPError:
            raise
        except (URLError, TimeoutError, ConnectionError):
            if is_connected:
                print("The server does not answer, still trying", flush=True)
            is_connected = False
        time.sleep(1)


def main() -> int:
    parser = argparse.ArgumentParser(description="Stream random sensor data.")
    parser.add_argument("--url", type=local_url, default="http://127.0.0.1:8000")
    parser.add_argument(
        "--seconds", type=float, default=float("inf"), help="stop after this long"
    )
    parser.add_argument("--seed", type=int, help="repeat the same random run")
    arguments = parser.parse_args()
    try:
        settings = Settings()  # type: ignore[call-arg]
    except ValidationError as error:
        print(f"Invalid settings, see .env.example:\n{error}", file=sys.stderr)
        return 2

    api = Api(arguments.url, settings)
    junction = JunctionStream(random.Random(arguments.seed), settings.stale_after_s)
    ids = [sensor.id for sensor in SENSORS]
    try:
        register_all(api, [(s.id, s.kind.label, s.is_critical) for s in SENSORS])
        print(f"Streaming from {len(ids)} sensors. Ctrl-C stops.", flush=True)
        try:
            stream(api, junction, arguments.seconds)
        except KeyboardInterrupt:
            print("Stopping", flush=True)
        finally:
            remove_all(api, ids)
    except HTTPError as error:
        print(f"The server answered {error.code} to {error.url}", file=sys.stderr)
        return 1
    except (URLError, TimeoutError, ConnectionError) as error:
        print(f"Cannot reach {arguments.url}: {error}", file=sys.stderr)
        return 1
    print("Sensors removed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
