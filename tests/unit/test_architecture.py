"""Enforces the layering rules from the design document."""

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
APP = ROOT / "app"
FRAMEWORKS = {"fastapi", "pydantic", "pydantic_settings", "sqlite3", "starlette"}
INFRASTRUCTURE = {
    "app.shared.api_security",
    "app.shared.body_limit",
    "app.shared.database",
}
CORE = sorted(
    path
    for path in APP.glob("modules/*/*.py")
    if path.parent.name != "modules" and path.name != "__init__.py"
)
SQL_REPOSITORIES = sorted(APP.rglob("sqlite_repo.py"))
OWNED_TABLES = {
    "telemetry": {"sensors", "heartbeats"},
    "health": {"sensor_transitions"},
    "alerts": {"alerts"},
    "junction": {"decisions"},
    "watchdog": {"clock_anomalies"},
    "events": {"events"},
    "thresholds": {"thresholds"},
}


def imports_of(path):
    imported = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    return imported


def name_of(path):
    return path.relative_to(APP).as_posix()


def test_files_were_found():
    assert len(CORE) >= 9
    assert len(SQL_REPOSITORIES) == len(OWNED_TABLES)


@pytest.mark.parametrize("path", CORE, ids=name_of)
def test_core_uses_only_its_own_module_and_shared(path):
    imported = imports_of(path)
    allowed = ("app.shared.", f"app.modules.{path.parent.name}.")

    assert not {name.split(".")[0] for name in imported} & FRAMEWORKS
    assert not [name for name in imported if ".adapters" in name]
    assert not imported & INFRASTRUCTURE
    assert not [
        name
        for name in imported
        if name.startswith("app.") and not name.startswith(allowed)
    ]


@pytest.mark.parametrize("path", sorted(APP.glob("modules/*/domain.py")), ids=name_of)
def test_domain_does_not_know_services_or_ports(path):
    assert not [n for n in imports_of(path) if n.endswith((".service", ".ports"))]


@pytest.mark.parametrize("path", sorted(APP.glob("shared/*.py")), ids=name_of)
def test_shared_does_not_know_the_modules(path):
    assert not [
        name
        for name in imports_of(path)
        if name.startswith("app.") and not name.startswith("app.shared")
    ]


@pytest.mark.parametrize("path", SQL_REPOSITORIES, ids=name_of)
def test_repository_touches_only_its_own_tables(path):
    [owner] = set(path.parts) & set(OWNED_TABLES)
    used = set(re.findall(r"(?:FROM|INTO|UPDATE|JOIN) ([a-z_]+)", path.read_text()))

    assert used <= OWNED_TABLES[owner]
