import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.modules.health.domain import SensorState
from app.modules.junction.domain import Reason
from app.modules.thresholds.domain import LIMITS, Problem
from app.shared.events import EventType
from app.shared.status import FaultCode
from tests.fakes import ADMIN_KEY, SENSOR_KEY, make_settings

STATIC = Path(__file__).parents[2] / "app" / "ui" / "static"
FILES = {
    "/": "text/html",
    "/ui/styles.css": "text/css",
} | {f"/ui/{path.name}": "text/javascript" for path in STATIC.glob("*.js")}
SVG_NAME = "http://www.w3.org/2000/svg"


@pytest.fixture
def client(tmp_path):
    settings = make_settings(database_path=str(tmp_path / "test.db"))
    with TestClient(create_app(settings)) as client:
        yield client


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


@pytest.mark.parametrize(("path", "media_type"), FILES.items())
def test_files_are_served_with_strict_headers(client, path, media_type):
    response = client.get(path)

    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith(media_type)
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    policy = response.headers["Content-Security-Policy"]
    assert "default-src 'none'" in policy
    assert "frame-ancestors 'none'" in policy
    assert "unsafe" not in policy
    assert ADMIN_KEY not in response.text
    assert SENSOR_KEY not in response.text


@pytest.mark.parametrize(
    "path", ["/ui/", "/ui/router.py", "/ui/../config.py", "/ui/%2e%2e/router.py"]
)
def test_nothing_else_is_served(client, path):
    assert client.get(path).status_code == 404


def test_page_works_without_the_internet_and_under_its_own_policy():
    page = read("index.html")

    everything = "".join(read(path.name) for path in STATIC.iterdir())
    assert "http" not in everything.replace(SVG_NAME, "").replace("`HTTP ", "")
    assert not re.search(r"<style|\sstyle=|\son\w+=|<script(?![^>]*\ssrc=)", page)


def test_sensor_text_is_never_inserted_as_html():
    script = "".join(read(path.name) for path in STATIC.glob("*.js"))

    assert not re.search(
        r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", script
    )


@pytest.mark.parametrize(
    "value", [*Reason, *SensorState, *FaultCode, *EventType, *Problem]
)
def test_every_value_has_a_text(value):
    assert re.search(rf"^\s+{value.value}:", read("view.js"), re.MULTILINE)


def test_page_has_every_element_the_scripts_use():
    script = "".join(read(path.name) for path in STATIC.glob("*.js"))
    used = set(re.findall(r"""\$\(["']([a-z-]+)["']\)""", script)) | set(LIMITS)
    ids = re.findall(r'\sid="([^"]+)"', read("index.html"))

    assert used <= set(ids)
    assert len(ids) == len(set(ids))


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_levels_filters_and_sorting():
    tests = Path(__file__).parents[1] / "ui_view.test.mjs"
    command = [shutil.which("node"), "--test", str(tests)]
    result = subprocess.run(command, capture_output=True, encoding="utf-8", timeout=30)

    assert result.returncode == 0, result.stdout + result.stderr
