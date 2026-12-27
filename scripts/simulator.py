"""Simulates ten sensors against a local server and shows how it reacts.

    python scripts/simulator.py critical

Reads the API keys and thresholds from the same .env file or environment
variables as the server. Registers its own sensors and removes them at the end.
"""

import argparse
import json
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from pydantic import ValidationError

from app.config import Settings

SENSOR_IDS = [f"sim-{number}" for number in range(1, 11)]
CRITICAL = SENSOR_IDS[0]
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

# Given a sensor and the seconds since the failure began, return the status to
# send, or None to stay silent.
Behaviour = Callable[[str, float], str | None]


@dataclass(frozen=True)
class Scenario:
    description: str
    expected_mode: str
    behaviour: Behaviour


def all_healthy(sensor_id: str, elapsed: float) -> str | None:
    return "OK"


def silent(count: int, first: int) -> Behaviour:
    affected = SENSOR_IDS[first : first + count]
    return lambda sensor_id, elapsed: None if sensor_id in affected else "OK"


def loose_cable(silence_s: float) -> Behaviour:
    period = int(silence_s) + 2

    def behaviour(sensor_id: str, elapsed: float) -> str | None:
        is_connected = int(elapsed) % period == 0
        return "OK" if sensor_id != CRITICAL or is_connected else None

    return behaviour


def broken_camera(sensor_id: str, elapsed: float) -> str | None:
    return "FAULT" if sensor_id == CRITICAL else "OK"


def build_scenarios(settings: Settings) -> dict[str, Scenario]:
    return {
        "healthy": Scenario("everything works", "SMART", all_healthy),
        "disconnect": Scenario(
            "3 regular sensors go silent", "SMART", silent(count=3, first=1)
        ),
        "majority": Scenario(
            "5 regular sensors go silent", "FIXED_TIME", silent(count=5, first=1)
        ),
        "critical": Scenario(
            "the critical sensor goes silent", "FIXED_TIME", silent(count=1, first=0)
        ),
        "flapping": Scenario(
            "the critical sensor has a loose cable",
            "FIXED_TIME",
            loose_cable(settings.stale_after_s),
        ),
        "fault": Scenario(
            "the critical camera is broken but still connected",
            "FIXED_TIME",
            broken_camera,
        ),
    }


class Api:
    def __init__(self, url: str, settings: Settings) -> None:
        self._url = url.rstrip("/")
        self._admin = settings.admin_api_key.get_secret_value()
        self._sensor = settings.sensor_api_key.get_secret_value()

    def register(self, sensor_id: str, sensor_type: str, is_critical: bool) -> None:
        body = {"id": sensor_id, "type": sensor_type, "is_critical": is_critical}
        self._call("POST", "/sensors", self._admin, body)

    def remove(self, sensor_id: str) -> None:
        self._call("DELETE", f"/sensors/{sensor_id}", self._admin)

    def send(self, sensor_id: str, heartbeat: dict[str, Any]) -> None:
        self._call("POST", f"/sensors/{sensor_id}/heartbeats", self._sensor, heartbeat)

    def acknowledge(self, alert_id: str) -> None:
        self._call("POST", f"/alerts/{alert_id}/acknowledge", self._admin)

    def read(self, path: str) -> Any:
        return self._call("GET", path, self._sensor)

    def _call(self, method: str, path: str, key: str, body: Any = None) -> Any:
        request = Request(
            f"{self._url}/api/v1{path}",
            data=None if body is None else json.dumps(body).encode(),
            headers={"X-API-Key": key, "Content-Type": "application/json"},
            method=method,
        )
        with urlopen(request, timeout=5) as response:
            return json.loads(response.read() or "null")


class Simulation:
    def __init__(self, api: Api, acknowledge: bool) -> None:
        self._api = api
        self._acknowledge = acknowledge
        self._seen_alerts: set[str] = set()
        self._started = time.monotonic()
        self._mode = ""
        self._reason = ""
        self._states: dict[str, str] = {}

    @property
    def mode(self) -> str:
        return self._mode

    def run(self, behaviour: Behaviour, seconds: float, until_smart: bool) -> None:
        """Send once per second until the time is up or the junction is smart."""
        started = time.monotonic()
        while (elapsed := time.monotonic() - started) < seconds:
            for sensor_id in SENSOR_IDS:
                status = behaviour(sensor_id, elapsed)
                if status:
                    fault = {"fault_code": "NO_IMAGE"} if status == "FAULT" else {}
                    self._api.send(sensor_id, {"status": status} | fault)
            self._show_changes()
            if until_smart and self._mode == "SMART":
                return
            time.sleep(1)

    def say(self, text: str) -> None:
        print(f"{time.monotonic() - self._started:6.1f}s  {text}", flush=True)

    def _show_changes(self) -> None:
        self._show_sensors()
        self._handle_alerts()
        decision = self._api.read("/junction/decision")
        if (decision["mode"], decision["reason"]) != (self._mode, self._reason):
            self._mode, self._reason = decision["mode"], decision["reason"]
            self.say(f"JUNCTION {self._mode} ({self._reason})")

    def _show_sensors(self) -> None:
        states = {s["sensor_id"]: s["state"] for s in self._api.read("/sensors/health")}
        changed: dict[str, list[str]] = {}
        for sensor_id in SENSOR_IDS:
            state = states.get(sensor_id, "REMOVED")
            if state != self._states.get(sensor_id):
                changed.setdefault(state, []).append(sensor_id)
            self._states[sensor_id] = state
        for state, sensor_ids in changed.items():
            self.say(f"{state}: {', '.join(sensor_ids)}")

    def _handle_alerts(self) -> None:
        for alert in self._api.read("/alerts"):
            is_new = alert["id"] not in self._seen_alerts
            if is_new and alert["needs_attention"] and alert["sensor_id"] in SENSOR_IDS:
                self._seen_alerts.add(alert["id"])
                name = f"{alert['fault_code']} on {alert['sensor_id']}"
                self.say(f"ALERT {name}")
                if not self._acknowledge:
                    continue
                self._api.acknowledge(alert["id"])
                self.say(f"ACKNOWLEDGED {name}: silenced, but still broken")


def simulate(
    simulation: Simulation, scenario: Scenario, settings: Settings, seconds: float
) -> bool:
    # Flapping sensors need the whole window to calm down before the hold time.
    patience = settings.recovery_hold_s + settings.flap_window_s + 30
    simulation.say("All sensors start sending")
    simulation.run(all_healthy, patience, until_smart=True)
    if simulation.mode != "SMART":
        simulation.say("The junction never became SMART. Are other sensors silent?")
        return False

    simulation.say(f"FAILURE: {scenario.description}")
    simulation.run(scenario.behaviour, seconds, until_smart=False)
    as_expected = simulation.mode == scenario.expected_mode

    simulation.say("REPAIRED: all sensors send again")
    simulation.run(all_healthy, patience, until_smart=True)
    return as_expected and simulation.mode == "SMART"


def register_all(api: Api, sensors: list[tuple[str, str, bool]]) -> None:
    """Each sensor is its id, its type and whether it is critical."""
    for sensor in sensors:
        try:
            api.register(*sensor)
        except HTTPError as error:
            if error.code != 409:  # Left over from an interrupted run.
                raise


def remove_all(api: Api, sensor_ids: list[str]) -> None:
    for sensor_id in sensor_ids:
        try:
            api.remove(sensor_id)
        except HTTPError as error:
            if error.code != 404:
                raise


def local_url(text: str) -> str:
    """Fake heartbeats must never reach a real junction."""
    parts = urlsplit(text)
    if parts.scheme not in {"http", "https"} or parts.hostname not in LOCAL_HOSTS:
        raise argparse.ArgumentTypeError("only a local server can be simulated")
    return text


def main() -> int:
    try:
        settings = Settings()  # type: ignore[call-arg]
    except ValidationError as error:
        print(f"Invalid settings, see .env.example:\n{error}", file=sys.stderr)
        return 2
    scenarios = build_scenarios(settings)
    parser = argparse.ArgumentParser(description="Simulate sensor failures.")
    parser.add_argument("scenario", choices=scenarios)
    parser.add_argument("--url", type=local_url, default="http://127.0.0.1:8000")
    parser.add_argument(
        "--seconds",
        type=float,
        default=settings.stale_after_s * 4 + 5,
        help="how long the failure lasts (default: %(default)s)",
    )
    parser.add_argument(
        "--manual",
        action="store_true",
        help="leave alerts for you to acknowledge on the monitoring page",
    )
    arguments = parser.parse_args()

    api = Api(arguments.url, settings)
    try:
        register_all(api, [(id_, "simulated", id_ == CRITICAL) for id_ in SENSOR_IDS])
        try:
            scenario = scenarios[arguments.scenario]
            simulation = Simulation(api, acknowledge=not arguments.manual)
            succeeded = simulate(simulation, scenario, settings, arguments.seconds)
        finally:
            remove_all(api, SENSOR_IDS)
    except HTTPError as error:
        print(f"The server answered {error.code} to {error.url}", file=sys.stderr)
        return 1
    except (URLError, TimeoutError) as error:
        print(f"Cannot reach {arguments.url}: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Stopped", file=sys.stderr)
        return 130
    print(f"Result: {'as expected' if succeeded else 'NOT as expected'}")
    return 0 if succeeded else 1


if __name__ == "__main__":
    sys.exit(main())
