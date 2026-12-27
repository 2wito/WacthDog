"""Runs the real server and the simulator as separate processes."""

import os
import socket
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from tests.fakes import ADMIN_KEY, SENSOR_KEY

SCRIPTS = Path(__file__).parents[2] / "scripts"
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


def run_script(name, environment, *arguments):
    return subprocess.run(
        [sys.executable, str(SCRIPTS / name), *arguments],
        cwd=Path(environment["WATCHDOG_DATABASE_PATH"]).parent,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_simulated_critical_failure(environment):
    url = f"http://127.0.0.1:{environment['TEST_PORT']}"
    result = run_script(
        "simulator.py", environment, "critical", "--url", url, "--seconds", "4"
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "FIXED_TIME (CRITICAL_SENSOR_UNHEALTHY)" in result.stdout
    assert "Result: as expected" in result.stdout
    assert ADMIN_KEY not in result.stdout + result.stderr


@pytest.mark.parametrize(
    "url", ["http://example.com", "https://10.0.0.5", "file:///etc/passwd", "nonsense"]
)
@pytest.mark.parametrize(
    ("script", "arguments"), [("simulator.py", ["critical"]), ("mock_stream.py", [])]
)
def test_scripts_refuse_remote_servers(tmp_path, url, script, arguments):
    environment = (
        os.environ | SHORT_THRESHOLDS | {"WATCHDOG_DATABASE_PATH": str(tmp_path / "x")}
    )
    result = run_script(script, environment, *arguments, "--url", url)

    assert result.returncode == 2
    assert "local" in result.stderr


def test_mock_stream_feeds_the_server_and_cleans_up(environment):
    url = f"http://127.0.0.1:{environment['TEST_PORT']}"
    result = run_script("mock_stream.py", environment, "--url", url, "--seconds", "3")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Sensors removed" in result.stdout
    with sqlite3.connect(environment["WATCHDOG_DATABASE_PATH"]) as database:
        assert database.execute("SELECT COUNT(*) FROM sensors").fetchone() == (0,)
        senders = "SELECT COUNT(DISTINCT sensor_id) FROM heartbeats"
        assert database.execute(senders).fetchone()[0] >= 12
    database.close()
