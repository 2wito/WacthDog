"""Runs the real server and the simulator as separate processes."""

import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from tests.fakes import ADMIN_KEY, SENSOR_KEY

SIMULATOR = Path(__file__).parents[2] / "scripts" / "simulator.py"
SHORT_THRESHOLDS = {
    "WATCHDOG_ADMIN_API_KEY": ADMIN_KEY,
    "WATCHDOG_SENSOR_API_KEY": SENSOR_KEY,
    "WATCHDOG_STALE_AFTER_S": "2",
    "WATCHDOG_RECOVERY_HOLD_S": "2",
    "WATCHDOG_FLAP_WINDOW_S": "15",
}


@pytest.fixture
def environment(tmp_path):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    environment = (
        os.environ
        | SHORT_THRESHOLDS
        | {"WATCHDOG_DATABASE_PATH": str(tmp_path / "test.db"), "TEST_PORT": str(port)}
    )
    command = [sys.executable, "-m", "uvicorn", "app.main:create_app", "--factory"]
    with (tmp_path / "server.log").open("w") as log:
        server = subprocess.Popen(
            [*command, "--port", str(port)],
            cwd=tmp_path,
            env=environment,
            stdout=log,
            stderr=log,
        )
        yield environment
        server.kill()
        server.wait()


def simulate(environment, *arguments):
    return subprocess.run(
        [sys.executable, str(SIMULATOR), *arguments],
        cwd=Path(environment["WATCHDOG_DATABASE_PATH"]).parent,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_simulated_critical_failure(environment):
    url = f"http://127.0.0.1:{environment['TEST_PORT']}"
    result = simulate(environment, "critical", "--url", url, "--seconds", "4")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "FIXED_TIME (CRITICAL_SENSOR_UNHEALTHY)" in result.stdout
    assert "Result: as expected" in result.stdout
    assert ADMIN_KEY not in result.stdout + result.stderr


@pytest.mark.parametrize(
    "url", ["http://example.com", "https://10.0.0.5", "file:///etc/passwd", "nonsense"]
)
def test_simulator_refuses_remote_servers(tmp_path, url):
    environment = (
        os.environ | SHORT_THRESHOLDS | {"WATCHDOG_DATABASE_PATH": str(tmp_path / "x")}
    )
    result = simulate(environment, "critical", "--url", url)

    assert result.returncode == 2
    assert "local" in result.stderr
